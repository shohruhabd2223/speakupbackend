from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models import Q
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import ApiError
from apps.core.idempotency import idempotent
from apps.core.models import AuditEntry, audit
from apps.core.permissions import IsModerator
from apps.core.utils import now

from .models import LEVEL_OF, LEVEL_ORDER, Appeal, Block, ModerationCase
from .serializers import AppealSerializer, BlockSerializer, ModerationCaseSerializer, ReportSerializer, RestrictionSerializer
from .services import active_restrictions, apply_decision

CFG = settings.SPEAKUP


class ReportsView(APIView):
    class Input(serializers.Serializer):
        call_id = serializers.CharField(max_length=40, required=False, allow_blank=True)
        reported_id = serializers.CharField(max_length=40)
        reported_name = serializers.CharField(max_length=80, required=False, allow_blank=True)
        category = serializers.ChoiceField(choices=list(LEVEL_OF))
        comment = serializers.CharField(max_length=1000, required=False, allow_blank=True)
        with_evidence = serializers.BooleanField(default=False)

    def get(self, request):
        return Response(ReportSerializer(ModerationCase.objects.filter(reporter=request.user), many=True).data)

    @idempotent
    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if v['reported_id'] == request.user.id:
            raise ApiError(400, 'cannot_report_self')
        reported = get_user_model().objects.filter(id=v['reported_id']).first()
        name = (reported.name if reported else '') or v.get('reported_name') or v['reported_id']
        # Both learners accept the 60 s safety buffer before every live call (RM-6), so a report from a call
        # carries the buffer; reports without a call (e.g. from history) have none.
        with_evidence = bool(v['with_evidence'] and v.get('call_id'))
        case = ModerationCase.open_case(
            category=v['category'], reported_id=v['reported_id'], reported_name=name, created_at=now(), reporter=request.user,
            comment=v.get('comment', ''), call_id=v.get('call_id', ''), with_evidence=with_evidence,
        )
        return Response(ReportSerializer(case).data, status=status.HTTP_201_CREATED)


class BlocksView(APIView):
    class Input(serializers.Serializer):
        user_id = serializers.CharField(max_length=40)
        name = serializers.CharField(max_length=80, required=False, allow_blank=True)

    def _list(self, user):
        return Response(BlockSerializer(Block.objects.filter(user=user), many=True).data)

    def get(self, request):
        return self._list(request.user)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        target_id = data.validated_data['user_id']
        if target_id == request.user.id:
            raise ApiError(400, 'cannot_block_self')
        target = get_user_model().objects.filter(id=target_id).first()
        name = (target.name if target else '') or data.validated_data.get('name') or target_id
        try:
            Block.objects.get_or_create(user=request.user, blocked_id=target_id, defaults={'name': name})
        except IntegrityError:
            pass
        return self._list(request.user)


class BlockDetailView(APIView):
    def delete(self, request, user_id: str):
        Block.objects.filter(user=request.user, blocked_id=user_id).delete()
        return Response(BlockSerializer(Block.objects.filter(user=request.user), many=True).data)


class RestrictionsView(APIView):
    def get(self, request):
        return Response(RestrictionSerializer(active_restrictions(request.user).select_related('case'), many=True).data)


class AppealsView(APIView):
    class Input(serializers.Serializer):
        case_number = serializers.CharField(max_length=16)
        text = serializers.CharField(max_length=1000)

    def get(self, request):
        return Response(AppealSerializer(Appeal.objects.filter(user=request.user).select_related('case'), many=True).data)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        case = ModerationCase.objects.filter(number=data.validated_data['case_number']).filter(Q(reported_id=user.id) | Q(reporter=user)).first()
        if not case:
            raise ApiError(404, 'case_not_found')
        if Appeal.objects.filter(user=user, case=case, status='pending').exists():
            raise ApiError(409, 'appeal_exists')
        appeal = Appeal.objects.create(user=user, case=case, text=data.validated_data['text'].strip(), due_at=now() + timedelta(days=CFG['APPEAL_DAYS']))
        audit(user, 'appeal.created', case.number)
        return Response(AppealSerializer(appeal).data, status=status.HTTP_201_CREATED)


class ModQueueView(APIView):
    permission_classes = [IsModerator]

    def get(self, request):
        cases = list(ModerationCase.objects.select_related('reporter').prefetch_related('appeals'))
        cases.sort(key=lambda c: (c.status == 'closed', LEVEL_ORDER[c.level], c.sla_due_at))
        return Response(ModerationCaseSerializer(cases, many=True).data)


def _case(pk: str) -> ModerationCase:
    case = ModerationCase.objects.filter(id=pk).first()
    if not case:
        raise ApiError(404, 'case_not_found')
    return case


class ModCaseView(APIView):
    permission_classes = [IsModerator]

    def get(self, request, pk: str):
        return Response(ModerationCaseSerializer(_case(pk)).data)


class ModEvidenceView(APIView):
    """Opening evidence is always written to the audit log (TZ §13)."""

    permission_classes = [IsModerator]

    def get(self, request, pk: str):
        case = _case(pk)
        if case.evidence_expires_at and case.evidence_expires_at < now():
            raise ApiError(410, 'evidence_expired')
        case.audit_viewed = True
        if case.status == 'open':
            case.status = 'in_review'
        case.save(update_fields=['audit_viewed', 'status'])
        audit(request.user, 'evidence.viewed', case.number)
        return Response(ModerationCaseSerializer(case).data)


class ModDecisionView(APIView):
    permission_classes = [IsModerator]

    class Input(serializers.Serializer):
        decision = serializers.ChoiceField(choices=[d for d, _ in ModerationCase.DECISIONS])
        note = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def post(self, request, pk: str):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        case = _case(pk)
        if case.status == 'closed':
            raise ApiError(409, 'case_closed')
        apply_decision(case, data.validated_data['decision'], data.validated_data.get('note', '').strip(), request.user)
        return Response(ModerationCaseSerializer(case).data)


class AuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEntry
        fields = ['id', 'actor', 'action', 'target', 'at']


class AuditView(APIView):
    permission_classes = [IsModerator]

    def get(self, request):
        return Response(AuditSerializer(AuditEntry.objects.all()[:200], many=True).data)

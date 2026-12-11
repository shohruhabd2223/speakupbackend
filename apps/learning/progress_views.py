import json

from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import ApiError

from .models import LearnerProgress

REQUIRED_KEYS = {'days', 'xp', 'activities', 'vocab'}


def _payload(p: LearnerProgress) -> dict:
    return {'version': p.version, 'updated_at': p.updated_at.isoformat() if p.version else None, 'data': p.data or None}


class ProgressView(APIView):
    """GET /progress/ · PUT /progress/ {version, data}. Keys inside `data` are stored exactly as sent."""

    class Input(serializers.Serializer):
        version = serializers.IntegerField(min_value=0)
        data = serializers.DictField()

    def get(self, request):
        p, _ = LearnerProgress.objects.get_or_create(user=request.user)
        return Response(_payload(p))

    def put(self, request):
        body = self.Input(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data['data']
        if not REQUIRED_KEYS.issubset(data):
            raise ApiError(400, 'invalid_progress')
        if len(json.dumps(data, ensure_ascii=False).encode()) > LearnerProgress.MAX_BYTES:
            raise ApiError(413, 'progress_too_large')
        p, _ = LearnerProgress.objects.get_or_create(user=request.user)
        if body.validated_data['version'] != p.version:
            # Another device saved first: the client merges and retries.
            return Response({'code': 'progress_conflict', **_payload(p)}, status=status.HTTP_409_CONFLICT)
        updated = LearnerProgress.objects.filter(pk=p.pk, version=p.version).update(data=data, version=p.version + 1)
        if not updated:
            p.refresh_from_db()
            return Response({'code': 'progress_conflict', **_payload(p)}, status=status.HTTP_409_CONFLICT)
        p.refresh_from_db()
        return Response(_payload(p))

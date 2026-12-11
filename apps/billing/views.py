from datetime import timedelta

from django.conf import settings
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import ApiError
from apps.core.idempotency import idempotent
from apps.core.models import audit
from apps.core.utils import now

from .models import PLANS, PROVIDERS, Payment
from .services import add_ai_minutes, add_live_call, entitlement_of, entitlements_payload

CFG = settings.SPEAKUP


class PlanListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response([{'id': pid, **data} for pid, data in PLANS.items()])


class EntitlementsView(APIView):
    def get(self, request):
        return Response(entitlements_payload(request.user))


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ['id', 'plan', 'provider', 'amount', 'currency', 'status', 'created_at']


class PaymentsView(APIView):
    """GET history · POST checkout. Production: create an invoice at Payme/Click and activate on their webhook."""

    class Input(serializers.Serializer):
        plan = serializers.ChoiceField(choices=[p for p in PLANS if p != 'free'])
        provider = serializers.ChoiceField(choices=PROVIDERS)

    def get(self, request):
        return Response(PaymentSerializer(request.user.payments.all(), many=True).data)

    @idempotent
    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        if not CFG['PAYMENTS_SANDBOX']:
            raise ApiError(501, 'payments_not_configured')
        plan = data.validated_data['plan']
        user = request.user
        payment = Payment.objects.create(user=user, plan=plan, provider=data.validated_data['provider'], amount=PLANS[plan]['price_uzs'], status='paid', provider_ref='sandbox')
        ent = entitlement_of(user)
        ent.plan = plan
        ent.provider = payment.provider
        ent.cancel_at_period_end = False
        ent.renews_at = now() + timedelta(days=365 if PLANS[plan]['period'] == 'year' else 30)
        ent.save()
        audit(user, 'payment.paid', f'{payment.id} {plan} {payment.amount} UZS')
        return Response(entitlements_payload(user), status=status.HTTP_201_CREATED)


class CancelView(APIView):
    @idempotent
    def post(self, request):
        ent = entitlement_of(request.user)
        if ent.plan == 'free':
            raise ApiError(409, 'no_subscription')
        ent.cancel_at_period_end = True
        ent.save(update_fields=['cancel_at_period_end'])
        audit(request.user, 'subscription.cancel', ent.plan)
        return Response(entitlements_payload(request.user))


class AiMinutesUsageView(APIView):
    """Client reports tutor session minutes; the server keeps the daily total (free limit 15)."""

    class Input(serializers.Serializer):
        minutes = serializers.FloatField(min_value=0, max_value=120)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        add_ai_minutes(request.user, data.validated_data['minutes'])
        return Response(entitlements_payload(request.user))


class LiveCallUsageView(APIView):
    def post(self, request):
        add_live_call(request.user)
        return Response(entitlements_payload(request.user))

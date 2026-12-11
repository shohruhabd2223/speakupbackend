import hashlib
import hmac
import re
import secrets

from django.conf import settings
from django.db import transaction
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.exceptions import ApiError
from apps.core.models import audit
from apps.core.utils import in_days, in_minutes, now

from .models import AgeVerification, Consent, NotificationSettings, OtpRequest, User
from .serializers import ConsentSerializer, NotificationSettingsSerializer, ProfileUpdateSerializer, UserSerializer

CFG = settings.SPEAKUP


def _hash(code: str) -> str:
    return hashlib.sha256((settings.SECRET_KEY + code).encode()).hexdigest()


def normalise_destination(destination: str, channel: str) -> str:
    value = destination.strip()
    if channel == 'email':
        value = value.lower()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[a-z]{2,}', value):
            raise ApiError(400, 'invalid_email')
        return value
    digits = re.sub(r'[^\d+]', '', value)
    if len(re.sub(r'\D', '', digits)) < 9:
        raise ApiError(400, 'invalid_phone')
    return digits if digits.startswith('+') else '+' + digits


def session_payload(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {'user': UserSerializer(user).data, 'access': str(refresh.access_token), 'refresh': str(refresh)}


def sign_in(login: str, **defaults) -> User:
    user = User.objects.filter(login=login).first()
    if user is None:
        user = User.objects.create_user(login, **defaults)
    elif user.delete_at:
        # Signing in during the 30-day window cancels the deletion (AC-32).
        user.delete_at = None
        user.is_active = True
        user.save(update_fields=['delete_at', 'is_active'])
    if not user.is_active:
        raise ApiError(403, 'account_disabled')
    return user


class OtpRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = 'otp'

    class Input(serializers.Serializer):
        destination = serializers.CharField(max_length=190)
        channel = serializers.ChoiceField(choices=['phone', 'email'])

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        channel = data.validated_data['channel']
        destination = normalise_destination(data.validated_data['destination'], channel)
        code = f'{secrets.randbelow(900000) + 100000}'
        otp = OtpRequest.objects.create(channel=channel, destination=destination, code_hash=_hash(code), expires_at=in_minutes(CFG['OTP_TTL_SECONDS'] / 60))
        # Production: send `code` through the SMS / e-mail gateway here (Eskiz, Playmobile, SMTP…).
        body = {'request_id': otp.id}
        if CFG['OTP_DEV_CODE']:
            body['dev_code'] = code
        return Response(body, status=status.HTTP_201_CREATED)


class OtpVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = 'otp'

    class Input(serializers.Serializer):
        request_id = serializers.CharField(max_length=24)
        code = serializers.CharField(max_length=12)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            otp = OtpRequest.objects.select_for_update().filter(id=data.validated_data['request_id'], used=False).first()
            if not otp or otp.expires_at < now():
                raise ApiError(410, 'otp_expired')
            if otp.tries >= CFG['OTP_MAX_TRIES']:
                raise ApiError(429, 'otp_locked')
            if not hmac.compare_digest(otp.code_hash, _hash(data.validated_data['code'].strip())):
                otp.tries += 1
                otp.save(update_fields=['tries'])
                raise ApiError(400, 'otp_invalid')
            otp.used = True
            otp.save(update_fields=['used'])
        extra = {'email': otp.destination} if otp.channel == 'email' else {'phone': otp.destination}
        user = sign_in(otp.login, ui_lang=_lang(request), **extra)
        return Response(session_payload(user))


class SocialView(APIView):
    """Google / Apple sign-in. Production: verify the provider ID token, then sign in by its `sub`."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = 'otp'

    class Input(serializers.Serializer):
        provider = serializers.ChoiceField(choices=['google', 'apple'])
        id_token = serializers.CharField(required=False, allow_blank=True)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        provider = data.validated_data['provider']
        if not CFG['SOCIAL_SANDBOX']:
            raise ApiError(501, 'social_not_configured')
        user = sign_in(f'{provider}:sandbox-user', email=f'{provider}.user@example.com', ui_lang=_lang(request))
        return Response(session_payload(user))


class LogoutView(APIView):
    def post(self, request):
        token = request.data.get('refresh') if isinstance(request.data, dict) else None
        if token:
            try:
                RefreshToken(token).blacklist()
            except TokenError:
                pass
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def put(self, request):
        serializer = ProfileUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data)

    patch = put

    def delete(self, request):
        user = request.user
        if not user.onboarded:
            # Registration stopped (e.g. under 13, AC-01): remove at once, nothing is kept.
            user.delete()
            return Response({'delete_at': now().isoformat()})
        user.delete_at = in_days(CFG['ACCOUNT_DELETE_DAYS'])
        user.is_active = False
        user.save(update_fields=['delete_at', 'is_active'])
        audit(user, 'account.delete_requested', user.id)
        return Response({'delete_at': user.delete_at.isoformat()})


class DevRoleView(APIView):
    """Demo role switch from Settings. Disabled unless ALLOW_ROLE_SWITCH (on in DEBUG)."""

    class Input(serializers.Serializer):
        role = serializers.ChoiceField(choices=[r for r, _ in User.ROLES])

    def post(self, request):
        if not CFG['ALLOW_ROLE_SWITCH']:
            raise ApiError(403, 'roles_are_server_managed')
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        user.role = data.validated_data['role']
        user.save(update_fields=['role'])
        audit(user, 'role.switched', user.role)
        return Response(UserSerializer(user).data)


class DevTrustView(APIView):
    """Demo: set your own trust level (e.g. T2 to try video). Disabled unless ALLOW_ROLE_SWITCH."""

    class Input(serializers.Serializer):
        level = serializers.ChoiceField(choices=['T1', 'T2'])

    def post(self, request):
        if not CFG['ALLOW_ROLE_SWITCH']:
            raise ApiError(403, 'roles_are_server_managed')
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        if user.age_band != 'adult' or not user.age_verified_at:
            raise ApiError(403, 'verify_required')
        user.trust_level = data.validated_data['level']
        user.save(update_fields=['trust_level'])
        audit(user, 'trust.switched', user.trust_level)
        return Response(UserSerializer(user).data)


class AgeStartView(APIView):
    class Input(serializers.Serializer):
        method = serializers.ChoiceField(choices=['oneid', 'document'])

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        check = AgeVerification.objects.create(user=request.user, method=data.validated_data['method'])
        # Production: return the OneID authorisation URL in redirect_url.
        return Response({'id': check.id, 'redirect_url': None}, status=status.HTTP_201_CREATED)


class AgeCompleteView(APIView):
    def get(self, request, pk: str):
        check = AgeVerification.objects.filter(id=pk, user=request.user).first()
        if not check:
            raise ApiError(404, 'verification_not_found')
        user = request.user
        if user.age_band != 'adult':
            check.status = 'rejected'
            check.completed_at = now()
            check.save(update_fields=['status', 'completed_at'])
            raise ApiError(403, 'age_mismatch')
        if check.status == 'pending':
            if not CFG['AGE_VERIFICATION_SANDBOX']:
                raise ApiError(409, 'verification_pending')
            check.status = 'approved'
            check.completed_at = now()
            check.save(update_fields=['status', 'completed_at'])
        if check.status != 'approved':
            raise ApiError(403, 'age_mismatch')
        user.age_verified_at = user.age_verified_at or now()
        if user.trust_level == 'T0':
            user.trust_level = 'T1'
        user.save(update_fields=['age_verified_at', 'trust_level'])
        audit(user, 'age.verified', check.method)
        return Response(UserSerializer(user).data)


def consents_of(user: User) -> list[Consent]:
    existing = {c.type: c for c in user.consents.all()}
    for type_, _ in Consent.TYPES:
        if type_ not in existing:
            granted = type_ in Consent.DEFAULT_GRANTED
            existing[type_] = Consent.objects.create(user=user, type=type_, granted=granted, granted_at=now() if granted else None)
    return [existing[t] for t, _ in Consent.TYPES]


class ConsentListView(APIView):
    class Input(serializers.Serializer):
        type = serializers.ChoiceField(choices=[t for t, _ in Consent.TYPES])

    def get(self, request):
        return Response(ConsentSerializer(consents_of(request.user), many=True).data)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        return _set_consent(request.user, data.validated_data['type'], True)


class ConsentDetailView(APIView):
    def delete(self, request, type_: str):
        if type_ not in dict(Consent.TYPES):
            raise ApiError(404, 'unknown_consent')
        return _set_consent(request.user, type_, False)


def _set_consent(user: User, type_: str, granted: bool) -> Response:
    items = consents_of(user)
    item = next(c for c in items if c.type == type_)
    item.granted = granted
    if granted:
        item.granted_at = now()
    else:
        item.revoked_at = now()
    item.save()
    return Response(ConsentSerializer(items, many=True).data)


class NotificationSettingsView(APIView):
    def _get(self, user: User) -> NotificationSettings:
        obj, _ = NotificationSettings.objects.get_or_create(user=user, defaults={'quiet_start': '22:00' if user.is_teen else '23:00'})
        return obj

    def get(self, request):
        return Response(NotificationSettingsSerializer(self._get(request.user)).data)

    def put(self, request):
        obj = self._get(request.user)
        serializer = NotificationSettingsSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        if request.user.is_teen:
            # Teen quiet hours are fixed 22:00–07:00 (SR-10, AC-30).
            obj.quiet_start, obj.quiet_end = '22:00', '07:00'
            obj.save(update_fields=['quiet_start', 'quiet_end'])
        return Response(NotificationSettingsSerializer(obj).data)

    patch = put


def _lang(request) -> str:
    code = (request.headers.get('Accept-Language') or 'uz')[:2].lower()
    return code if code in ('uz', 'ru', 'en') else 'uz'

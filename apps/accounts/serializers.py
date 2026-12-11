from rest_framework import serializers

from apps.core.exceptions import ApiError

from .models import Consent, NotificationSettings, User

GOALS = {'ielts', 'work', 'travel', 'conversation', 'study'}
INTERESTS_MAX = 12


class UserSerializer(serializers.ModelSerializer):
    premium = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'name', 'email', 'phone', 'birth_year', 'age_band', 'age_verified_at', 'trust_level', 'role', 'cefr',
            'speaking_band', 'goals', 'track', 'l1', 'timezone', 'interests', 'ui_lang', 'daily_minutes', 'target_band',
            'target_level', 'exam_date', 'country', 'premium', 'created_at', 'clean_sessions', 'onboarded',
        ]

    OPTIONAL_BLANK = ('email', 'phone', 'cefr', 'target_level', 'country')

    def get_premium(self, user) -> bool:
        return user.is_premium

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for key in self.OPTIONAL_BLANK:
            if data.get(key) == '':
                data[key] = None
        return data


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Fields a learner may change. Role, trust level, age band and premium are server-managed."""

    class Meta:
        model = User
        fields = [
            'name', 'birth_year', 'goals', 'track', 'l1', 'timezone', 'interests', 'ui_lang', 'daily_minutes',
            'target_band', 'target_level', 'exam_date', 'country', 'onboarded', 'cefr',
        ]
        extra_kwargs = {f: {'required': False} for f in fields}

    def validate_name(self, value: str) -> str:
        return value.strip()[:80]

    def validate_birth_year(self, value: int) -> int:
        user = self.instance
        if user and user.birth_year and user.onboarded and value != user.birth_year:
            # Age band decides Teen protections (BR-01): it cannot be changed after onboarding.
            raise ApiError(403, 'birth_year_locked')
        if value < 1900:
            raise serializers.ValidationError('Invalid year.')
        return value

    def validate_goals(self, value):
        if not isinstance(value, list) or any(g not in GOALS for g in value):
            raise serializers.ValidationError('Unknown goal.')
        return value

    def validate_interests(self, value):
        if not isinstance(value, list) or len(value) > INTERESTS_MAX or any(not isinstance(x, str) or len(x) > 30 for x in value):
            raise serializers.ValidationError('Invalid interests.')
        return value

    def validate_daily_minutes(self, value):
        if value not in (10, 20, 30):
            raise serializers.ValidationError('Use 10, 20 or 30.')
        return value

    def validate_target_band(self, value):
        if value is not None and not (1 <= value <= 9):
            raise serializers.ValidationError('Band is 1–9.')
        return value

    def validate_country(self, value):
        return (value or '').upper()[:2]

    def update(self, instance, validated):
        if 'birth_year' in validated:
            band = User.age_band_for(validated['birth_year'])
            if band is None:
                # AC-01: under 13 — nothing about the child is kept.
                instance.delete()
                raise ApiError(403, 'under_13')
            instance.age_band = band
            if band == 'teen' and instance.trust_level in ('T1', 'T2', 'T3'):
                instance.trust_level = 'T0'
        for key in ('target_level', 'cefr', 'country'):
            if key in validated and validated[key] is None:
                validated[key] = ''
        return super().update(instance, validated)


class ConsentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Consent
        fields = ['type', 'granted', 'granted_at', 'revoked_at']


class NotificationSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationSettings
        fields = ['push', 'email', 'telegram', 'reminder_time', 'quiet_start', 'quiet_end']

    def validate(self, attrs):
        for key in ('reminder_time', 'quiet_start', 'quiet_end'):
            value = attrs.get(key)
            if value is not None:
                parts = value.split(':')
                if len(parts) != 2 or not all(p.isdigit() for p in parts) or int(parts[0]) > 23 or int(parts[1]) > 59:
                    raise serializers.ValidationError({key: 'Use HH:MM.'})
        return attrs

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone as dj_tz

from apps.core.utils import short_id


def user_id():
    return short_id('u', 8)


def otp_id():
    return short_id('otp', 10)


def av_id():
    return short_id('av', 10)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, login: str, password: str | None = None, **extra):
        user = self.model(login=login, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, login: str, password: str | None = None, **extra):
        extra.update(is_staff=True, is_superuser=True, role='admin', trust_level='T3', onboarded=True)
        extra.setdefault('name', 'Admin')
        extra.setdefault('birth_year', 1990)
        return self.create_user(login, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Learner / staff account. Fields mirror `User` in frontend/src/api/types.ts (TZ §16)."""

    AGE_BANDS = [('teen', 'Teen 13–17'), ('adult', 'Adult 18+')]
    TRUST = [('T0', 'T0 new'), ('T1', 'T1 age verified'), ('T2', 'T2 trusted'), ('T3', 'T3 community'), ('restricted', 'Restricted')]
    ROLES = [('learner', 'Learner'), ('teacher', 'Teacher'), ('moderator', 'Moderator'), ('methodist', 'Methodist'), ('admin', 'Admin')]
    CEFR = [(x, x) for x in ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')]
    TRACKS = [('IELTS', 'IELTS'), ('CEFR', 'CEFR')]
    LANGS = [('uz', 'uz'), ('ru', 'ru'), ('en', 'en')]

    id = models.CharField(primary_key=True, max_length=24, default=user_id, editable=False)
    # Unique sign-in handle: "phone:+998901234567", "email:a@b.uz", "google:<sub>" or a staff username.
    login = models.CharField(max_length=190, unique=True)
    name = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)

    birth_year = models.PositiveSmallIntegerField(default=0)
    age_band = models.CharField(max_length=5, choices=AGE_BANDS, default='adult')
    age_verified_at = models.DateTimeField(null=True, blank=True)
    trust_level = models.CharField(max_length=10, choices=TRUST, default='T0')
    role = models.CharField(max_length=10, choices=ROLES, default='learner')

    cefr = models.CharField(max_length=2, choices=CEFR, blank=True)
    speaking_band = models.JSONField(null=True, blank=True)
    goals = models.JSONField(default=list, blank=True)
    track = models.CharField(max_length=5, choices=TRACKS, default='IELTS')
    l1 = models.CharField(max_length=8, default='uz')
    timezone = models.CharField(max_length=64, default='Asia/Tashkent')
    interests = models.JSONField(default=list, blank=True)
    ui_lang = models.CharField(max_length=2, choices=LANGS, default='uz')
    daily_minutes = models.PositiveSmallIntegerField(default=20)
    target_band = models.FloatField(null=True, blank=True)
    target_level = models.CharField(max_length=2, choices=CEFR, blank=True)
    exam_date = models.DateField(null=True, blank=True)
    country = models.CharField(max_length=2, blank=True)
    clean_sessions = models.PositiveIntegerField(default=0)
    onboarded = models.BooleanField(default=False)

    created_at = models.DateTimeField(default=dj_tz.now)
    delete_at = models.DateTimeField(null=True, blank=True, help_text='Account deletion is scheduled for this time (AC-32).')
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UserManager()
    USERNAME_FIELD = 'login'
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name or self.login} ({self.id})'

    @property
    def is_teen(self) -> bool:
        return self.age_band == 'teen'

    @property
    def is_premium(self) -> bool:
        ent = getattr(self, 'entitlement', None)
        return bool(ent and ent.is_premium)

    def has_consent(self, type_: str) -> bool:
        found = self.consents.filter(type=type_).first()
        return found.granted if found else type_ in Consent.DEFAULT_GRANTED

    @staticmethod
    def age_band_for(birth_year: int) -> str | None:
        """None = under 13 (blocked, AC-01)."""
        age = dj_tz.localdate().year - int(birth_year)
        if age < 13:
            return None
        return 'teen' if age < 18 else 'adult'


class OtpRequest(models.Model):
    id = models.CharField(primary_key=True, max_length=24, default=otp_id, editable=False)
    channel = models.CharField(max_length=5, choices=[('phone', 'phone'), ('email', 'email')])
    destination = models.CharField(max_length=190)
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def login(self) -> str:
        return f'{self.channel}:{self.destination}'


class Consent(models.Model):
    TYPES = [('ai_feedback', 'AI feedback'), ('captions', 'Captions'), ('training', 'Model training'), ('evidence_buffer', 'Evidence buffer')]
    DEFAULT_GRANTED = {'ai_feedback'}

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='consents')
    type = models.CharField(max_length=20, choices=TYPES)
    granted = models.BooleanField(default=False)
    granted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'type'], name='uniq_consent')]
        ordering = ['id']


class NotificationSettings(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='notification_settings')
    push = models.BooleanField(default=True)
    email = models.BooleanField(default=False)
    telegram = models.BooleanField(default=False)
    reminder_time = models.CharField(max_length=5, default='19:00')
    quiet_start = models.CharField(max_length=5, default='23:00')
    quiet_end = models.CharField(max_length=5, default='07:00')


class AgeVerification(models.Model):
    """OneID / document check (TZ §12). In sandbox mode it is approved at once."""

    id = models.CharField(primary_key=True, max_length=24, default=av_id, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='age_verifications')
    method = models.CharField(max_length=10, choices=[('oneid', 'OneID'), ('document', 'Document')])
    status = models.CharField(max_length=10, default='pending', choices=[('pending', 'pending'), ('approved', 'approved'), ('rejected', 'rejected')])
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

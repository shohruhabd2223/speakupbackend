from datetime import timedelta

from django.conf import settings
from django.db import models

from apps.core.utils import short_id

LEVEL_OF = {
    'nudity': 'M3', 'minor': 'M3', 'threat': 'M3', 'self_harm': 'M3',
    'harassment': 'M2', 'hate': 'M2', 'contact': 'M2', 'scam': 'M2',
    'spam': 'M1', 'other': 'M1',
}
# Moderator response SLA (TZ §13): M3 15 min, M2 2 h, M1 24 h.
SLA_MINUTES = {'M3': 15, 'M2': 120, 'M1': 60 * 24, 'M0': 60 * 24}
LEVEL_ORDER = {'M3': 0, 'M2': 1, 'M1': 2, 'M0': 3}


def case_id():
    return short_id('c', 8)


def appeal_id():
    return short_id('ap', 8)


def restriction_id():
    return short_id('rs', 8)


class ModerationCase(models.Model):
    CATEGORIES = [(c, c) for c in LEVEL_OF]
    LEVELS = [(x, x) for x in ('M0', 'M1', 'M2', 'M3')]
    STATUS = [('open', 'open'), ('in_review', 'in_review'), ('closed', 'closed')]
    DECISIONS = [(d, d) for d in ('dismiss', 'warn', 'restrict_24h', 'restrict_7d', 'ban', 'age_recheck')]

    id = models.CharField(primary_key=True, max_length=24, default=case_id, editable=False)
    number = models.CharField(max_length=16, unique=True)
    call_id = models.CharField(max_length=40, blank=True)
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports_made')
    reporter_name = models.CharField(max_length=80, blank=True)
    # Reported side can be a real user or a demo partner (p-…), so the id is kept as text too.
    reported_id = models.CharField(max_length=40, db_index=True)
    reported_name = models.CharField(max_length=80)
    category = models.CharField(max_length=12, choices=CATEGORIES)
    comment = models.TextField(blank=True)
    level = models.CharField(max_length=2, choices=LEVELS)
    status = models.CharField(max_length=10, choices=STATUS, default='open')
    source = models.CharField(max_length=4, choices=[('user', 'user'), ('ai', 'ai')], default='user')
    ai_signal = models.CharField(max_length=255, blank=True)
    has_evidence = models.BooleanField(default=False)
    evidence_expires_at = models.DateTimeField(null=True, blank=True)
    sla_due_at = models.DateTimeField()
    audit_viewed = models.BooleanField(default=False)
    decision = models.CharField(max_length=12, choices=DECISIONS, blank=True)
    decision_note = models.TextField(blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.number} {self.level} {self.category}'

    @classmethod
    def next_number(cls) -> str:
        last = cls.objects.order_by('-number').values_list('number', flat=True).first()
        n = int(last.split('-')[1]) + 1 if last else 10001
        return f'R-{n}'

    @classmethod
    def open_case(cls, *, category, reported_id, reported_name, created_at, reporter=None, comment='', call_id='', source='user', ai_signal='', with_evidence=False):
        level = LEVEL_OF[category]
        return cls.objects.create(
            number=cls.next_number(), call_id=call_id or '', reporter=reporter, reporter_name=getattr(reporter, 'name', '') or '',
            reported_id=reported_id, reported_name=reported_name, category=category, comment=comment or '', level=level,
            source=source, ai_signal=ai_signal, has_evidence=with_evidence,
            evidence_expires_at=created_at + timedelta(days=settings.SPEAKUP['EVIDENCE_DAYS']) if with_evidence else None,
            sla_due_at=created_at + timedelta(minutes=SLA_MINUTES[level]), created_at=created_at,
        )


class Block(models.Model):
    """Blocked people are never matched again (BR-10)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks')
    blocked_id = models.CharField(max_length=40)
    name = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['user', 'blocked_id'], name='uniq_block')]


class Restriction(models.Model):
    id = models.CharField(primary_key=True, max_length=24, default=restriction_id, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='restrictions')
    reason = models.CharField(max_length=120)
    scope = models.CharField(max_length=4, choices=[('live', 'live'), ('all', 'all')], default='live')
    case = models.ForeignKey(ModerationCase, null=True, blank=True, on_delete=models.SET_NULL, related_name='restrictions')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class Appeal(models.Model):
    STATUS = [('pending', 'pending'), ('upheld', 'upheld'), ('rejected', 'rejected')]
    id = models.CharField(primary_key=True, max_length=24, default=appeal_id, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='appeals')
    case = models.ForeignKey(ModerationCase, on_delete=models.CASCADE, related_name='appeals')
    text = models.TextField(max_length=1000)
    status = models.CharField(max_length=10, choices=STATUS, default='pending')
    decision_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    due_at = models.DateTimeField()

    class Meta:
        ordering = ['-created_at']

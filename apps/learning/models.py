from django.conf import settings
from django.db import models

from apps.core.utils import short_id


def content_id():
    return short_id('ct', 8)


def eval_id():
    return short_id('ev', 8)


class LessonAttempt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lesson_attempts')
    lesson_key = models.CharField(max_length=20)  # "IELTS-3"
    choice = models.PositiveSmallIntegerField()
    correct = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class PlacementRecord(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='placements')
    answers = models.JSONField()
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AiReviewRecord(models.Model):
    """Every AI estimate is kept with its model version so a learner can report an error (AC-36)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ai_reviews')
    skill = models.CharField(max_length=10)
    scale = models.CharField(max_length=5)
    request = models.JSONField()
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class TutorTurnLog(models.Model):
    """Text of tutor turns is kept only with the training consent; otherwise only metadata."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tutor_turns')
    scenario_id = models.CharField(max_length=40)
    text = models.TextField(blank=True)
    reply = models.TextField(blank=True)
    refusal = models.CharField(max_length=20, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class ContentItem(models.Model):
    """Methodist review of lessons, including AI drafts (BR-09, AC-35)."""

    STATUS = [('draft', 'draft'), ('approved', 'approved'), ('rejected', 'rejected')]
    id = models.CharField(primary_key=True, max_length=24, default=content_id, editable=False)
    title = models.CharField(max_length=200)
    track = models.CharField(max_length=5, choices=[('IELTS', 'IELTS'), ('CEFR', 'CEFR')])
    cefr = models.CharField(max_length=2)
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=10, choices=STATUS, default='draft')
    origin = models.CharField(max_length=10, choices=[('methodist', 'methodist'), ('ai', 'ai')], default='methodist')
    approved_by = models.CharField(max_length=120, blank=True)
    body = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.title


class EvalRun(models.Model):
    """Model quality runs for the release gate (MAE ≤ 0.5, accent gap ≤ 0.25, M3 recall ≥ 99%)."""

    id = models.CharField(primary_key=True, max_length=24, default=eval_id, editable=False)
    model = models.CharField(max_length=80)
    set = models.CharField(max_length=80)
    metrics = models.JSONField()
    passed = models.BooleanField()
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['-created_at']

    @staticmethod
    def gate(metrics: dict, moderation: bool) -> bool:
        if moderation:
            return metrics.get('m3_recall', 0) >= 0.99
        return metrics.get('mae', 9) <= 0.5 and metrics.get('accent_gap', 9) <= 0.25 and metrics.get('m3_recall', 0) >= 0.99


class LearnerProgress(models.Model):
    """The learner's study state (XP, streak days, vocabulary, mistakes, writing, mock attempts …) as one document.

    The client keeps a copy for offline use and syncs it here; `version` grows on every save so two devices
    can detect a conflict (409) and merge.
    """

    MAX_BYTES = 3 * 1024 * 1024

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='progress')
    data = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def summary(self) -> dict:
        d = self.data or {}
        return {
            'xp': d.get('xp', 0),
            'days': len(d.get('days', [])),
            'vocab': len(d.get('vocab', [])),
            'mistakes_open': sum(1 for m in d.get('mistakes', []) if m.get('status') == 'open'),
            'writing': len(d.get('writing', [])),
        }


class AiErrorReport(models.Model):
    """“Report an AI error” from any AI answer (AC-36): goes to the quality team with the model version."""

    KINDS = [('tutor', 'tutor'), ('review', 'review'), ('pronunciation', 'pronunciation'), ('feedback', 'feedback')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='ai_error_reports')
    kind = models.CharField(max_length=14, choices=KINDS)
    source = models.CharField(max_length=10, blank=True)
    model_version = models.CharField(max_length=80, blank=True)
    content = models.TextField(max_length=4000)
    comment = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, default='open', choices=[('open', 'open'), ('resolved', 'resolved')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

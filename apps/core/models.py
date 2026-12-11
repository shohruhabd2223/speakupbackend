from django.conf import settings
from django.db import models

from .utils import short_id


def audit_id():
    return short_id('a', 10)


class AuditEntry(models.Model):
    """Who did what (evidence viewed, case decided, content approved …) — TZ §13, NFR audit."""

    id = models.CharField(primary_key=True, max_length=24, default=audit_id, editable=False)
    actor = models.CharField(max_length=120)
    actor_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    action = models.CharField(max_length=80)
    target = models.CharField(max_length=255)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-at']
        verbose_name_plural = 'audit entries'

    def __str__(self):
        return f'{self.at:%Y-%m-%d %H:%M} {self.actor} {self.action} {self.target}'


def audit(user, action: str, target: str) -> AuditEntry:
    name = (getattr(user, 'name', '') or getattr(user, 'id', '') or 'system') if user else 'system'
    return AuditEntry.objects.create(actor=name, actor_user=user if getattr(user, 'pk', None) else None, action=action, target=target[:255])


class IdempotencyRecord(models.Model):
    """Stored response for a POST with Idempotency-Key (payments, reports, cancel)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    key = models.CharField(max_length=80)
    path = models.CharField(max_length=200)
    status_code = models.PositiveSmallIntegerField()
    body = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'key', 'path'], name='uniq_idempotency')]

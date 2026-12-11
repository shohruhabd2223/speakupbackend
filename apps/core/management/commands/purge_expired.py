"""python manage.py purge_expired — retention rules (run daily from cron / Task Scheduler in production).

* accounts whose 30-day deletion window has passed are removed (AC-32);
* the 60 s evidence buffer is dropped after 30 days;
* used or old OTP codes and idempotency records are cleaned up.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import OtpRequest
from apps.core.models import IdempotencyRecord, audit
from apps.safety.models import ModerationCase


class Command(BaseCommand):
    help = 'Delete data whose retention period has ended.'

    def handle(self, *args, **options):
        now = timezone.now()
        users = get_user_model().objects.filter(delete_at__isnull=False, delete_at__lte=now)
        removed = users.count()
        for user in users:
            audit(None, 'account.deleted', user.id)
        users.delete()
        evidence = ModerationCase.objects.filter(has_evidence=True, evidence_expires_at__lte=now).update(has_evidence=False)
        otps = OtpRequest.objects.filter(created_at__lte=now - timedelta(days=1)).delete()[0]
        keys = IdempotencyRecord.objects.filter(created_at__lte=now - timedelta(days=7)).delete()[0]
        self.stdout.write(f'Purged: {removed} accounts, {evidence} evidence buffers, {otps} OTP codes, {keys} idempotency keys.')

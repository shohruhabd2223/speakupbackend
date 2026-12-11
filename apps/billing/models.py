from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.utils import short_id

PLANS = {
    'free': {'price_uzs': 0, 'price_usd': 0, 'period': None},
    'premium_month': {'price_uzs': 79000, 'price_usd': 6.99, 'period': 'month'},
    'premium_year': {'price_uzs': 690000, 'price_usd': 59.99, 'period': 'year'},
}
PROVIDERS = ['payme', 'click', 'card', 'app_store', 'google_play']


def payment_id():
    return short_id('pay', 8)


class Entitlement(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='entitlement')
    plan = models.CharField(max_length=20, default='free', choices=[(p, p) for p in PLANS])
    provider = models.CharField(max_length=20, blank=True, choices=[(p, p) for p in PROVIDERS])
    renews_at = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)

    @property
    def is_premium(self) -> bool:
        if self.plan == 'free':
            return False
        return not (self.renews_at and self.renews_at < timezone.now() and self.cancel_at_period_end)


class UsageDay(models.Model):
    """Daily usage for free-plan limits (15 AI minutes, 3 live calls). Day = Asia/Tashkent date."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='usage_days')
    day = models.DateField()
    ai_minutes = models.FloatField(default=0)
    live_calls = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'day'], name='uniq_usage_day')]


class Payment(models.Model):
    STATUS = [('pending', 'pending'), ('paid', 'paid'), ('refunded', 'refunded'), ('failed', 'failed')]
    id = models.CharField(primary_key=True, max_length=24, default=payment_id, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payments')
    plan = models.CharField(max_length=20)
    provider = models.CharField(max_length=20)
    amount = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, default='UZS')
    status = models.CharField(max_length=10, choices=STATUS, default='pending')
    provider_ref = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

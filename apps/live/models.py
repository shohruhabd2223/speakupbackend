from django.conf import settings
from django.db import models

from apps.core.utils import short_id


def call_id():
    return short_id('call', 8)


class Call(models.Model):
    END_REASONS = [(x, x) for x in ('normal', 'partner_left', 'report', 'safety', 'next', 'network')]

    id = models.CharField(primary_key=True, max_length=24, default=call_id, editable=False)
    user_a = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='calls_a')
    user_b = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='calls_b')
    demo_partner = models.CharField(max_length=20, blank=True, help_text='Demo partner id when no real learner was available.')
    mode = models.CharField(max_length=5, default='voice')
    topic = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=12, blank=True, choices=END_REASONS)

    class Meta:
        ordering = ['-started_at']

    def has_member(self, user) -> bool:
        return user.pk in (self.user_a_id, self.user_b_id)


class CallRating(models.Model):
    call = models.ForeignKey(Call, on_delete=models.CASCADE, related_name='ratings')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='call_ratings')
    rating = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['call', 'user'], name='uniq_call_rating')]

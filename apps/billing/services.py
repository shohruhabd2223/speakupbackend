from django.conf import settings
from django.utils import timezone

from apps.core.exceptions import ApiError

from .models import Entitlement, UsageDay

CFG = settings.SPEAKUP


def entitlement_of(user) -> Entitlement:
    ent, _ = Entitlement.objects.get_or_create(user=user)
    if ent.plan != 'free' and not ent.is_premium:
        # Cancelled subscription reached the end of its period.
        ent.plan, ent.provider, ent.renews_at, ent.cancel_at_period_end = 'free', '', None, False
        ent.save()
    return ent


def usage_of(user) -> UsageDay:
    usage, _ = UsageDay.objects.get_or_create(user=user, day=timezone.localdate())
    return usage


def limits_for(ent: Entitlement) -> dict:
    if ent.is_premium:
        return {'ai_minutes_per_day': None, 'live_calls_per_day': None, 'full_mocks': True, 'detailed_pronunciation': True, 'partner_filters': True}
    return {
        'ai_minutes_per_day': CFG['FREE_AI_MINUTES_PER_DAY'], 'live_calls_per_day': CFG['FREE_LIVE_CALLS_PER_DAY'],
        'full_mocks': False, 'detailed_pronunciation': False, 'partner_filters': False,
    }


def entitlements_payload(user) -> dict:
    ent = entitlement_of(user)
    usage = usage_of(user)
    return {
        'plan': ent.plan,
        'renews_at': ent.renews_at.isoformat() if ent.renews_at else None,
        'cancel_at_period_end': ent.cancel_at_period_end,
        'provider': ent.provider or None,
        'limits': limits_for(ent),
        'usage': {'ai_minutes_today': round(usage.ai_minutes, 1), 'live_calls_today': usage.live_calls},
    }


def ensure_ai_allowed(user) -> None:
    limit = limits_for(entitlement_of(user))['ai_minutes_per_day']
    if limit is not None and usage_of(user).ai_minutes >= limit:
        raise ApiError(429, 'ai_limit_reached')


def live_calls_left(user) -> int | None:
    limit = limits_for(entitlement_of(user))['live_calls_per_day']
    return None if limit is None else max(0, limit - usage_of(user).live_calls)


def add_ai_minutes(user, minutes: float) -> None:
    usage = usage_of(user)
    usage.ai_minutes = round(usage.ai_minutes + max(0.0, min(minutes, 120.0)), 1)
    usage.save(update_fields=['ai_minutes'])


def add_live_call(user) -> None:
    left = live_calls_left(user)
    if left == 0:
        raise ApiError(429, 'live_limit_reached')
    usage = usage_of(user)
    usage.live_calls += 1
    usage.save(update_fields=['live_calls'])

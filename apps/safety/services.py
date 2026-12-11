from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q

from apps.core.models import audit
from apps.core.utils import now

from .models import Block, ModerationCase, Restriction


def blocked_ids(user) -> set[str]:
    """Both directions: people I blocked and people who blocked me (BR-10)."""
    mine = set(Block.objects.filter(user=user).values_list('blocked_id', flat=True))
    theirs = set(Block.objects.filter(blocked_id=user.id).values_list('user_id', flat=True))
    return mine | theirs


def active_restrictions(user):
    return Restriction.objects.filter(user=user).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now()))


def is_live_restricted(user) -> bool:
    return user.trust_level == 'restricted' or active_restrictions(user).exists()


def apply_decision(case: ModerationCase, decision: str, note: str, moderator) -> ModerationCase:
    case.decision = decision
    case.decision_note = note
    case.status = 'closed'
    case.decided_at = now()
    case.save()
    audit(moderator, f'case.{decision}', f'{case.number}{" · " + note if note else ""}')

    target = get_user_model().objects.filter(id=case.reported_id).first()
    if not target:
        return case  # demo partner or deleted account
    if decision == 'restrict_24h':
        Restriction.objects.create(user=target, reason=f'{case.category} ({case.level})', scope='live', case=case, expires_at=now() + timedelta(hours=24))
    elif decision == 'restrict_7d':
        Restriction.objects.create(user=target, reason=f'{case.category} ({case.level})', scope='live', case=case, expires_at=now() + timedelta(days=7))
    elif decision == 'ban':
        Restriction.objects.create(user=target, reason=f'{case.category} ({case.level})', scope='all', case=case)
        target.trust_level = 'restricted'
        target.save(update_fields=['trust_level'])
    elif decision == 'age_recheck':
        target.trust_level = 'T0'
        target.age_verified_at = None
        target.save(update_fields=['trust_level', 'age_verified_at'])
    if decision != 'dismiss' and target.clean_sessions:
        target.clean_sessions = 0
        target.save(update_fields=['clean_sessions'])
    return case

import secrets
from datetime import timedelta

from django.utils import timezone


def short_id(prefix: str, size: int = 8) -> str:
    """Readable string ids like u-3f9a1c2b (the frontend treats ids as opaque strings)."""
    return f'{prefix}-{secrets.token_hex(size // 2 + size % 2)[:size]}'


def now():
    return timezone.now()


def in_days(days: float):
    return timezone.now() + timedelta(days=days)


def in_minutes(minutes: float):
    return timezone.now() + timedelta(minutes=minutes)


def local_day() -> str:
    """Calendar day in the server time zone (Asia/Tashkent) — daily limits reset at local midnight."""
    return timezone.localdate().isoformat()


def request_lang(request) -> str:
    """uz | ru | en from Accept-Language (first two letters), uz by default."""
    raw = (request.headers.get('Accept-Language') or '').strip().lower()
    code = raw[:2]
    return code if code in {'uz', 'ru', 'en'} else 'uz'

from functools import wraps

from django.db import IntegrityError
from rest_framework.response import Response

from .models import IdempotencyRecord


def idempotent(view_method):
    """Replays the first response for the same (user, Idempotency-Key, path)."""

    @wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = (request.headers.get('Idempotency-Key') or '').strip()[:80]
        user = request.user
        if not key or not getattr(user, 'pk', None):
            return view_method(self, request, *args, **kwargs)
        found = IdempotencyRecord.objects.filter(user=user, key=key, path=request.path).first()
        if found:
            return Response(found.body, status=found.status_code, headers={'Idempotent-Replayed': 'true'})
        response = view_method(self, request, *args, **kwargs)
        if 200 <= response.status_code < 300:
            try:
                IdempotencyRecord.objects.create(user=user, key=key, path=request.path, status_code=response.status_code, body=response.data)
            except IntegrityError:
                pass
        return response

    return wrapper

from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken


@database_sync_to_async
def _user_from_token(raw: str):
    try:
        token = AccessToken(raw)
    except TokenError:
        return None
    return get_user_model().objects.filter(id=token.get('user_id'), is_active=True).first()


class JwtQueryAuthMiddleware(BaseMiddleware):
    """WebSocket auth: ws://…/ws/match/?token=<access JWT>."""

    async def __call__(self, scope, receive, send):
        query = parse_qs((scope.get('query_string') or b'').decode())
        raw = (query.get('token') or [''])[0]
        scope['user'] = await _user_from_token(raw) if raw else None
        return await super().__call__(scope, receive, send)

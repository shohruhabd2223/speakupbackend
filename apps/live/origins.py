"""Which web pages may open the live-call WebSocket (/ws/match/)."""
from channels.security.websocket import OriginValidator
from django.conf import settings


class SiteOriginValidator(OriginValidator):
    """
    Allows this site's own hosts (ALLOWED_HOSTS) and the frontend origins in CORS_ALLOWED_ORIGINS,
    so a frontend on another domain (for example GitHub Pages) can connect. Settings are read on
    every connection, so they can change without rebuilding the ASGI app.
    """

    def __init__(self, application):
        super().__init__(application, [])

    def valid_origin(self, parsed_origin):
        hosts = list(settings.ALLOWED_HOSTS)
        if settings.DEBUG and not hosts:
            hosts = ['localhost', '127.0.0.1', '[::1]']
        self.allowed_origins = hosts + list(getattr(settings, 'CORS_ALLOWED_ORIGINS', []))
        return super().valid_origin(parsed_origin)

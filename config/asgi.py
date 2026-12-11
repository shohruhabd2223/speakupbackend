import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from apps.live.auth import JwtQueryAuthMiddleware  # noqa: E402
from apps.live.origins import SiteOriginValidator  # noqa: E402
from apps.live.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter(
    {
        'http': django_asgi_app,
        'websocket': SiteOriginValidator(JwtQueryAuthMiddleware(URLRouter(websocket_urlpatterns))),
    }
)

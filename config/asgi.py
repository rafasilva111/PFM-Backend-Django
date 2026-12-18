"""
ASGI config for the GoodBites project.

Follows the Channels ordering: set DJANGO_SETTINGS_MODULE, build the Django ASGI
app (which calls django.setup()), and only then import anything that touches
models (the websocket routing).
"""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.conf import settings  # noqa: E402
from django.core.asgi import get_asgi_application  # noqa: E402

django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from config.websocket.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(
        AuthMiddlewareStack(URLRouter(websocket_urlpatterns))
    ),
})


class UrlPrefixMiddleware:
    """Mark ``settings.URL_PREFIX`` as the ASGI ``root_path``.

    Behind the ProjDashboard proxy the full path arrives (``/pfm/ws/...``).
    Django strips the prefix through ``FORCE_SCRIPT_NAME``; Channels' URLRouter
    strips ``root_path``, so the WebSocket routes keep matching ``ws/...``.
    Paths outside the prefix pass untouched.
    """

    def __init__(self, app, prefix):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if (
            self.prefix
            and scope["type"] in ("http", "websocket")
            and (scope["path"] == self.prefix or scope["path"].startswith(self.prefix + "/"))
        ):
            scope = {**scope, "root_path": self.prefix}
        return await self.app(scope, receive, send)


if settings.URL_PREFIX:
    application = UrlPrefixMiddleware(application, settings.URL_PREFIX)

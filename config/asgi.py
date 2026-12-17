"""
ASGI config for web_project project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.0/howto/deployment/asgi/
"""

import os
from django.core.asgi import get_asgi_application
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack
from config.websocket.routing import websocket_urlpatterns
from django.conf import settings

import sys
sys.path.append(settings.BASE_DIR)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")



application = ProtocolTypeRouter({
    "http": get_asgi_application(),
    "websocket": AuthMiddlewareStack(
        URLRouter(
            websocket_urlpatterns
        )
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


application = UrlPrefixMiddleware(application, getattr(settings, "URL_PREFIX", ""))


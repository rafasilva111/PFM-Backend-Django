"""
Rate limiting for the web login / password-reset forms (django-ratelimit).

nginx overwrites X-Real-IP with the client address, so it is safe to trust here;
without the proxy (local runs) REMOTE_ADDR is used.
"""


def client_ip(group, request):
    return request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR", "")


LOGIN_RATE_PER_IP = "20/m"
LOGIN_RATE_PER_ACCOUNT = "5/m"
PASSWORD_RESET_RATE = "5/h"

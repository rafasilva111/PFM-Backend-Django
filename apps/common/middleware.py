from django.core.exceptions import PermissionDenied

from apps.common.access import can_use_dashboard

# Paths an authenticated non-dashboard user may still reach (login flow, API, assets).
_EXEMPT_PREFIXES = (
    "/api/",
    "/static/",
    "/login",
    "/logout",
    "/password_reset",
    "/reset/",
    "/user/register/",
    "/health",
)


class DashboardAccessMiddleware:
    """
    The web dashboard is for staff, company and admin accounts only
    (``can_use_dashboard``). Any other session-authenticated user gets the 403
    page on every dashboard URL. This is defence in depth on top of the check in
    the login view, and covers every function and class view.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and not request.path.startswith(_EXEMPT_PREFIXES)
            and not can_use_dashboard(user)
        ):
            raise PermissionDenied("This account cannot use the dashboard.")
        return self.get_response(request)

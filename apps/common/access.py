"""
Who may use the web dashboard.

App users (Normal / Premium) only exist for the Android app and the REST API;
the dashboard is for staff, company and admin accounts.
"""

DASHBOARD_USER_TYPES = (
    "Application Staff",
    "Application Admin",
    "Company Staff",
    "Company Admin",
)


def can_use_dashboard(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return getattr(user, "type", None) in DASHBOARD_USER_TYPES

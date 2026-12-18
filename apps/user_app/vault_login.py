"""Sign in from ProjDashboard's vault ("Sign in as" on a login secret).

The vault signs a short-lived token with a key it shares with this app
(VAULT_LOGIN_KEY) and opens ``auth/vault-login?token=...`` in a new tab. This view
checks the signature, the age (VAULT_LOGIN_MAX_AGE seconds) and that the token
was not used before, then signs that account in.

Off unless VAULT_LOGIN_KEY is set, and by default only when ENVIRONMENT is dev
(see VAULT_LOGIN_ENABLED in config/settings.py). When off, the URL is a 404.
"""

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.core import signing
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect
from django.views.decorators.cache import never_cache

from apps.common.access import can_use_dashboard

log = logging.getLogger(__name__)

# Must match apps/vault/signin.py in ProjDashboard.
SALT = "projdash.vault-login"


def read_token(token):
    """The login a valid, unused token names, or None."""
    try:
        payload = signing.loads(
            token, key=settings.VAULT_LOGIN_KEY, salt=SALT, max_age=settings.VAULT_LOGIN_MAX_AGE
        )
    except signing.BadSignature:  # also SignatureExpired
        return None
    if not isinstance(payload, dict):
        return None
    login_name, jti = payload.get("sub"), payload.get("jti")
    if not isinstance(login_name, str) or not isinstance(jti, str) or not jti:
        return None
    # One use only: the first request marks the token id as used.
    if not cache.add(f"vault-login:{jti}", 1, timeout=settings.VAULT_LOGIN_MAX_AGE * 2):
        return None
    return login_name


@never_cache
def vault_login(request):
    if not settings.VAULT_LOGIN_ENABLED:
        raise Http404
    login_name = read_token(request.GET.get("token", ""))
    user = None
    if login_name:
        User = get_user_model()
        user = User.objects.filter(**{f"{User.USERNAME_FIELD}__iexact": login_name}).first()
    if user is None or not user.is_active or not can_use_dashboard(user):
        log.warning("Vault sign-in refused (login=%r)", login_name)
        messages.error(request, "This sign-in link is invalid or has expired. Try again from the vault.")
        return redirect("login")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    # Ends with the browser session, like a login without "remember me".
    request.session.set_expiry(0)
    log.warning("Vault sign-in as %s", user.get_username())
    response = redirect("home")
    response["Referrer-Policy"] = "no-referrer"
    return response

"""Verification of the ID tokens the app gets from "Sign in with Google"."""

from dataclasses import dataclass

from django.conf import settings
from google.auth import exceptions as google_exceptions
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

CLOCK_SKEW_SECONDS = 10


class GoogleAuthDisabled(Exception):
    """GOOGLE_OAUTH_CLIENT_ID is not set on this server."""


class GoogleAuthUnavailable(Exception):
    """Google's signing keys could not be fetched, so the token can't be checked right now."""


class InvalidGoogleToken(Exception):
    """Forged, expired, issued for another app, or without a verified email."""


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str  # the account's permanent id; the email can change
    email: str
    name: str


def verify_google_token(token):
    """Check signature, issuer, audience and expiry, and return who signed in."""
    # Without an audience the library would accept tokens issued for any app.
    if not settings.GOOGLE_OAUTH_CLIENT_ID:
        raise GoogleAuthDisabled

    try:
        claims = id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
            audience=settings.GOOGLE_OAUTH_CLIENT_ID,
            clock_skew_in_seconds=CLOCK_SKEW_SECONDS,
        )
    except google_exceptions.TransportError as e:
        raise GoogleAuthUnavailable from e
    except (ValueError, google_exceptions.GoogleAuthError) as e:
        raise InvalidGoogleToken from e

    if not claims.get("sub") or not claims.get("email") or claims.get("email_verified") is not True:
        raise InvalidGoogleToken

    return GoogleIdentity(sub=claims["sub"], email=claims["email"], name=claims.get("name") or "")

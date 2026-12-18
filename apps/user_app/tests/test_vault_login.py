"""Sign in from ProjDashboard's vault: apps/user_app/vault_login.py."""

import secrets

from django.core import signing
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.user_app.models import User
from apps.user_app.vault_login import SALT

KEY = "test-vault-login-key"


def make_token(login, key=KEY, jti=None):
    return signing.dumps(
        {"sub": login, "jti": jti or secrets.token_hex(16)}, key=key, salt=SALT
    )


@override_settings(VAULT_LOGIN_ENABLED=True, VAULT_LOGIN_KEY=KEY, VAULT_LOGIN_MAX_AGE=60)
class VaultLoginTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="staff@example.com",
            password="unused-password",
            birth_date=timezone.now(),
            type=User.UserType.APP_STAFF,
        )
        self.url = reverse("vault_login")

    def get(self, token):
        return self.client.get(self.url, {"token": token})

    def test_signs_in_and_goes_home(self):
        response = self.get(make_token("staff@example.com"))
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_login_is_case_insensitive(self):
        self.get(make_token("Staff@Example.com"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_token_works_once(self):
        token = make_token("staff@example.com")
        self.get(token)
        self.client.logout()
        response = self.get(token)
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_key_refused(self):
        response = self.get(make_token("staff@example.com", key="another-key"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_tampered_token_refused(self):
        token = make_token("staff@example.com")
        self.get(token[:-2] + ("aa" if not token.endswith("aa") else "bb"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_expired_token_refused(self):
        token = make_token("staff@example.com")
        with self.settings(VAULT_LOGIN_MAX_AGE=-1):
            self.get(token)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_missing_token_refused(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)

    def test_unknown_login_refused(self):
        self.get(make_token("nobody@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_inactive_user_refused(self):
        self.user.is_active = False
        self.user.save()
        self.get(make_token("staff@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_app_only_account_refused(self):
        User.objects.create_user(
            email="normal@example.com", password="unused-password", birth_date=timezone.now()
        )
        self.get(make_token("normal@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(VAULT_LOGIN_ENABLED=False)
    def test_disabled_is_404(self):
        response = self.get(make_token("staff@example.com"))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("_auth_user_id", self.client.session)

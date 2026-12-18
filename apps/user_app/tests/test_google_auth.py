"""Sign in with Google: login / registration, linking, and token verification."""

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from google.auth import exceptions as google_exceptions
from rest_framework.test import APIClient

from apps.user_app.google_auth import (
    GoogleAuthDisabled, GoogleAuthUnavailable, GoogleIdentity, InvalidGoogleToken, verify_google_token,
)
from apps.user_app.models import User

PASSWORD = "A-strong-pass-1234!"
CLIENT_ID = "web-client-id"
VERIFY = "apps.user_app.google_auth.id_token.verify_oauth2_token"


def claims(**extra):
    return {"sub": "google-1", "email": "ana@gmail.com", "email_verified": True, "name": "Ana Silva", **extra}


@override_settings(GOOGLE_OAUTH_CLIENT_ID=CLIENT_ID)
class VerifyGoogleTokenTest(SimpleTestCase):
    @patch(VERIFY)
    def test_valid_token_is_checked_against_our_client_id(self, verify):
        verify.return_value = claims()
        self.assertEqual(verify_google_token("token"), GoogleIdentity("google-1", "ana@gmail.com", "Ana Silva"))
        self.assertEqual(verify.call_args.kwargs["audience"], CLIENT_ID)

    @patch(VERIFY)
    def test_unverified_or_missing_email_is_invalid(self, verify):
        for bad in (claims(email_verified=False), claims(email=None), claims(sub="")):
            verify.return_value = bad
            with self.subTest(bad), self.assertRaises(InvalidGoogleToken):
                verify_google_token("token")

    @patch(VERIFY)
    def test_library_errors(self, verify):
        for raised, expected in (
            (ValueError("expired"), InvalidGoogleToken),
            (google_exceptions.GoogleAuthError("wrong issuer"), InvalidGoogleToken),
            (google_exceptions.TransportError("offline"), GoogleAuthUnavailable),
        ):
            verify.side_effect = raised
            with self.subTest(raised), self.assertRaises(expected):
                verify_google_token("token")

    @patch(VERIFY)
    def test_without_client_id_no_token_is_accepted(self, verify):
        with override_settings(GOOGLE_OAUTH_CLIENT_ID=""), self.assertRaises(GoogleAuthDisabled):
            verify_google_token("token")
        verify.assert_not_called()


@override_settings(GOOGLE_OAUTH_CLIENT_ID=CLIENT_ID)
class GoogleApiTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        patcher = patch(VERIFY, return_value=claims())
        self.verify = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, name, body=None):
        return self.client.post(reverse(name), {"id_token": "token"} if body is None else body, format="json")


class GoogleLoginTest(GoogleApiTestCase):
    def login(self, body=None):
        return self.post("api_google_login", body)

    def test_first_login_creates_an_account_without_password(self):
        response = self.login()
        self.assertEqual(response.status_code, 200, response.content)
        user = User.objects.get(google_sub="google-1")
        self.assertEqual((user.email, user.name, user.username), ("ana@gmail.com", "Ana Silva", "ana"))
        self.assertEqual(user.type, User.UserType.NORMAL)
        self.assertFalse(user.has_usable_password())

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        session = self.client.get(reverse("api_auth"))
        self.assertEqual(session.status_code, 200)
        self.assertIs(session.data["google_linked"], True)
        self.assertNotIn("google_sub", session.data)

    def test_long_or_missing_name(self):
        self.verify.return_value = claims(name="x" * 60)
        self.login()
        self.assertEqual(User.objects.get().name, "x" * 40)
        self.verify.return_value = claims(sub="google-2", email="rui@gmail.com", name=None)
        self.login()
        self.assertEqual(User.objects.get(google_sub="google-2").name, "rui")

    def test_next_login_uses_the_same_account_even_if_the_google_email_changed(self):
        self.login()
        self.verify.return_value = claims(email="new@gmail.com")
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(User.objects.get().email, "ana@gmail.com")

    def test_unlinked_account_with_the_same_email_is_refused_and_unchanged(self):
        User.objects.create_user(email="Ana@gmail.com", password=PASSWORD, name="Ana", username="ana")
        response = self.login()
        self.assertEqual(response.status_code, 409)
        self.assertIn("errors", response.data)
        user = User.objects.get()
        self.assertIsNone(user.google_sub)
        self.assertTrue(user.check_password(PASSWORD))

    def test_disabled_account_is_refused(self):
        self.login()
        User.objects.update(is_active=False)
        self.assertEqual(self.login().status_code, 403)

    def test_invalid_or_missing_token_is_400(self):
        self.verify.side_effect = ValueError("bad")
        self.assertEqual(self.login().status_code, 400)
        self.assertEqual(self.login({}).status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_google_unreachable_or_feature_off_is_503(self):
        self.verify.side_effect = google_exceptions.TransportError("offline")
        self.assertEqual(self.login().status_code, 503)
        with override_settings(GOOGLE_OAUTH_CLIENT_ID=""):
            self.assertEqual(self.login().status_code, 503)


class GoogleLinkTest(GoogleApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(email="ana@gmail.com", password=PASSWORD, name="Ana", username="ana")

    def link(self):
        return self.post("api_google_link")

    def test_requires_login(self):
        self.assertEqual(self.link().status_code, 401)

    def test_after_linking_both_ways_of_logging_in_work(self):
        self.client.force_authenticate(user=self.user)
        response = self.link()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(response.data["google_linked"], True)
        self.assertEqual(self.link().status_code, 200)  # repeating it changes nothing

        self.client.force_authenticate(user=None)
        self.assertEqual(self.post("api_google_login").status_code, 200)
        self.assertEqual(self.post("api_login", {"email": "ana@gmail.com", "password": PASSWORD}).status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_google_account_of_another_user_is_refused(self):
        User.objects.create_user(email="bob@example.com", password=PASSWORD, name="Bob", google_sub="google-1")
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.link().status_code, 409)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.google_sub)

    def test_a_second_google_account_is_refused(self):
        User.objects.filter(pk=self.user.pk).update(google_sub="google-0")
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.link().status_code, 409)
        self.user.refresh_from_db()
        self.assertEqual(self.user.google_sub, "google-0")

    def test_invalid_token_is_400_so_the_app_keeps_its_session(self):
        self.verify.side_effect = ValueError("bad")
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.link().status_code, 400)

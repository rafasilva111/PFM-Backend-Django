"""
REST API tests: happy path, unauthenticated -> 401, other users' data -> 404 /
hidden, invalid parameters -> 400, and the shared error / pagination shapes.
"""

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.recipe_app.models import Recipe
from apps.user_app.models import User

PASSWORD = "A-strong-pass-1234!"

NO_THROTTLE = {
    "DEFAULT_THROTTLE_RATES": {"login": None, "register": None},
}


def make_user(username, **extra):
    return User.objects.create_user(
        email=f"{username}@example.com",
        password=PASSWORD,
        username=username,
        name=username.title(),
        **extra,
    )


class ApiTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = make_user("alice", weight=60, height=170, fmc_token="alice-device-token")
        self.bob = make_user("bob")
        self.client = APIClient()

    def login(self, user):
        self.client.force_authenticate(user=user)


class AuthTests(ApiTestCase):
    def test_login_returns_tokens(self):
        response = self.client.post(
            reverse("api_login"), {"email": "alice@example.com", "password": PASSWORD}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("access_token", response.data)
        self.assertIn("refresh_token", response.data)

    def test_login_wrong_password_is_rejected_with_error_shape(self):
        response = self.client.post(
            reverse("api_login"), {"email": "alice@example.com", "password": "nope"}, format="json"
        )
        self.assertIn(response.status_code, (400, 401))
        self.assertIn("errors", response.data)

    def test_session_requires_authentication(self):
        response = self.client.get(reverse("api_auth"))
        self.assertEqual(response.status_code, 401)
        self.assertIn("errors", response.data)

    def test_register_rejects_weak_password(self):
        response = self.client.post(
            reverse("api_auth"),
            {"email": "carol@example.com", "username": "carol", "name": "Carol", "password": "123"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_register_cannot_choose_account_type(self):
        response = self.client.post(
            reverse("api_auth"),
            {
                "email": "mallory@example.com", "username": "mallory", "name": "Mallory",
                "password": PASSWORD, "type": User.UserType.APP_ADMIN,
            },
            format="json",
        )
        if response.status_code == 201:
            self.assertNotEqual(User.objects.get(email="mallory@example.com").type, User.UserType.APP_ADMIN)

    def test_logout_with_invalid_token_is_400_not_500(self):
        self.login(self.alice)
        response = self.client.delete(reverse("api_auth"), {"refresh": "not-a-token"}, format="json")
        self.assertEqual(response.status_code, 400)


class UserTests(ApiTestCase):
    def test_own_profile_is_complete_but_hides_fcm_token(self):
        self.login(self.alice)
        response = self.client.get(reverse("api_user"), {"id": self.alice.id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], "alice@example.com")
        self.assertNotIn("fmc_token", response.data)

    def test_other_users_private_data_is_not_exposed(self):
        self.login(self.bob)
        response = self.client.get(reverse("api_user"), {"id": self.alice.id})
        self.assertEqual(response.status_code, 200)
        for field in ("email", "birth_date", "weight", "height", "sex", "fmc_token"):
            self.assertNotIn(field, response.data)

    def test_missing_user_is_404(self):
        self.login(self.bob)
        response = self.client.get(reverse("api_user"), {"id": 999999})
        self.assertEqual(response.status_code, 404)

    def test_non_numeric_id_is_400(self):
        self.login(self.bob)
        response = self.client.get(reverse("api_user"), {"id": "abc"})
        self.assertEqual(response.status_code, 400)

    def test_patch_cannot_change_account_type(self):
        self.login(self.alice)
        response = self.client.patch(reverse("api_user"), {"type": User.UserType.APP_ADMIN}, format="json")
        self.alice.refresh_from_db()
        self.assertNotEqual(self.alice.type, User.UserType.APP_ADMIN)
        self.assertEqual(response.status_code, 400)

    def test_user_list_is_paginated_and_bounded(self):
        self.login(self.alice)
        response = self.client.get(reverse("api_user_list"), {"page": 1, "page_size": 5})
        self.assertEqual(response.status_code, 200)
        self.assertIn("_metadata", response.data)
        self.assertIn("result", response.data)

        for bad in ({"page": "abc"}, {"page_size": 1000000}):
            response = self.client.get(reverse("api_user_list"), bad)
            self.assertEqual(response.status_code, 400, bad)


class RecipeTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.public = Recipe.objects.create(title="Soup", description="Hot", created_by=self.alice, is_public=True)
        self.private = Recipe.objects.create(title="Secret", description="Shh", created_by=self.alice, is_public=False)

    def test_recipe_list_requires_authentication(self):
        self.assertEqual(self.client.get(reverse("api_recipe_list")).status_code, 401)

    def test_recipe_list_hides_other_users_private_recipes(self):
        self.login(self.bob)
        response = self.client.get(reverse("api_recipe_list"), {"page": 1, "page_size": 10})
        self.assertEqual(response.status_code, 200)
        ids = {recipe["id"] for recipe in response.data["result"]}
        self.assertIn(self.public.id, ids)
        self.assertNotIn(self.private.id, ids)

    def test_private_recipe_detail_is_404_for_others(self):
        self.login(self.bob)
        response = self.client.get(reverse("api_recipe"), {"id": self.private.id})
        self.assertEqual(response.status_code, 404)

    def test_owner_sees_private_recipe(self):
        self.login(self.alice)
        response = self.client.get(reverse("api_recipe"), {"id": self.private.id})
        self.assertEqual(response.status_code, 200)

    def test_only_owner_can_delete(self):
        self.login(self.bob)
        self.assertEqual(self.client.delete(f"{reverse('api_recipe')}?id={self.public.id}").status_code, 404)
        self.assertTrue(Recipe.objects.filter(id=self.public.id).exists())

        self.login(self.alice)
        self.assertEqual(self.client.delete(f"{reverse('api_recipe')}?id={self.public.id}").status_code, 204)

    def test_liked_recipes_text_search_does_not_crash(self):
        self.login(self.alice)
        response = self.client.get(reverse("api_recipes_liked"), {"search_string": "soup"})
        self.assertEqual(response.status_code, 200)


@override_settings(PUBLIC_API_DOCS=False)
class DocsTests(ApiTestCase):
    def test_docs_are_not_public(self):
        self.assertNotEqual(self.client.get("/docs/").status_code, 200)

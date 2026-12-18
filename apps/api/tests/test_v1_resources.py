"""
The v1 contract the Android app depends on: routes, query parameters, status codes and
field names of every resource. v1 is frozen, so a failure here means an app would break.
"""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.api.tests.test_api import ApiTestCase, make_user
from apps.calendar_app.models import CalendarEntry
from apps.common.constants import MAX_USER_NORMAL_GROUPS, MAX_USER_NORMAL_SAVED_RECIPES, MAX_USER_NORMAL_SHOPPING_LISTS
from apps.group_app.models import Group, GroupInvite
from apps.ingredient_app.models import Ingredient as Product
from apps.notification_app.models import Notification
from apps.recipe_app.models import Comment, Ingredient, IngredientQuantity, Recipe, RecipeRating, RecipeReport, Tag
from apps.shopping_app.models import ShoppingIngredient, ShoppingList
from apps.user_app.models import Follow, FollowRequest, Goal, User

GOAL = {
    "goal": 1, "calories": 2000, "fat_upper_limit": 70, "fat_lower_limit": 50, "saturated_fat": 20,
    "carbohydrates": 250, "proteins_upper_limit": 120, "proteins_lower_limit": 60,
}
USER_SIMPLE_FIELDS = {
    "id", "name", "description", "profile_type", "verified", "image", "type", "follows_c", "followers_c",
}


class V1TestCase(ApiTestCase):
    """``call("get", "api_recipe", id=3)`` is ``GET recipe?id=3``."""

    def setUp(self):
        super().setUp()
        self.login(self.alice)

    def call(self, method, name, body=None, **params):
        query = "&".join(f"{key}={value}" for key, value in params.items())
        url = reverse(name) + (f"?{query}" if query else "")
        return getattr(self.client, method)(url, body, format="json")

    def assertStatus(self, response, status):
        self.assertEqual(response.status_code, status, getattr(response, "data", response))
        if status >= 400:
            self.assertEqual(set(response.data), {"errors"})
            self.assertIsInstance(response.data["errors"], dict)
        return response

    def assertBadIds(self, *calls):
        """Each (method, route) answers 400 without an id or with a malformed one, and 404 for an unknown one."""
        for method, name in calls:
            with self.subTest(method=method, route=name):
                self.assertStatus(self.call(method, name, {}), 400)
                self.assertStatus(self.call(method, name, {}, id="abc"), 400)
                self.assertStatus(self.call(method, name, {}, id=999999), 404)


class AuthenticationTest(V1TestCase):
    ROUTES = [
        ("get", "api_auth"), ("delete", "api_auth"), ("get", "api_user"), ("patch", "api_user"), ("delete", "api_user"),
        ("get", "api_user_list"), ("post", "follow"), ("delete", "follow"), ("get", "follow_requests_list"),
        ("post", "follow_requests"), ("delete", "follow_requests"), ("get", "users_to_follow_list"),
        ("get", "user_follows_list"), ("get", "user_followers_list"), ("get", "goals"), ("post", "goals"),
        ("delete", "goals"), ("get", "ideal_weight"), ("get", "api_notification"), ("patch", "api_notification"),
        ("delete", "api_notification"), ("get", "api_notification_list"), ("patch", "api_notification_list"),
        ("delete", "api_notification_list"), ("get", "api_recipe"), ("post", "api_recipe"), ("delete", "api_recipe"),
        ("get", "api_comment"), ("post", "api_comment"), ("patch", "api_comment"), ("delete", "api_comment"),
        ("get", "api_comment_list"), ("post", "api_comment_like"), ("delete", "api_comment_like"),
        ("get", "api_recipe_background"), ("get", "api_recipes_liked"), ("post", "api_recipes_liked"),
        ("delete", "api_recipes_liked"), ("get", "api_recipes_saved"), ("post", "api_recipes_saved"),
        ("delete", "api_recipes_saved"), ("get", "api_recipes_created"), ("get", "api_recipe_report"),
        ("post", "api_recipe_report"), ("patch", "api_recipe_report"), ("delete", "api_recipe_report"),
        ("get", "api_recipe_report_list"), ("get", "api_recipe_rating"), ("post", "api_recipe_rating"),
        ("delete", "api_recipe_rating"), ("get", "api_recipe_rating_list"), ("get", "api_calendar"),
        ("post", "api_calendar"), ("patch", "api_calendar"), ("delete", "api_calendar"), ("get", "api_calendar_list"),
        ("get", "api_calendar_ingredients_list"), ("patch", "api_calendar_list_check"), ("get", "api_shopping_list"),
        ("post", "api_shopping_list"), ("patch", "api_shopping_list"), ("delete", "api_shopping_list"),
        ("get", "api_shopping_lists"), ("get", "api_group"), ("post", "api_group"), ("patch", "api_group"),
        ("delete", "api_group"), ("get", "api_groups"), ("get", "api_group_invites"), ("post", "api_group_invite"),
        ("patch", "api_group_invite"), ("delete", "api_group_invite"),
    ]

    def test_every_route_needs_a_token(self):
        self.client.force_authenticate(user=None)
        for method, name in self.ROUTES:
            with self.subTest(method=method, route=name):
                self.assertStatus(self.call(method, name, {}), 401)

    def test_unsupported_method_is_405(self):
        self.assertStatus(self.call("put", "api_recipe", {}), 405)


class AccountTest(V1TestCase):
    def test_register_login_refresh_logout(self):
        self.client.force_authenticate(user=None)
        body = {"email": "carol@example.com", "username": "carol", "name": "Carol", "password": "A-strong-pass-1234!",
                "birth_date": "1990-05-04T00:00:00Z", "height": 165, "weight": 55, "sex": "F", "activity_level": "1.2",
                "fmc_token": "device"}
        created = self.assertStatus(self.call("post", "api_auth", body), 201).data
        self.assertEqual(created["birth_date"][:10], "1990-05-04")
        self.assertIn("T", created["birth_date"])
        self.assertEqual((created["user_portion"], created["height"], created["type"]), (-1, 165.0, "Normal"))
        self.assertNotIn("password", created)
        self.assertNotIn("fmc_token", created)

        tokens = self.assertStatus(self.call("post", "api_login", {"email": body["email"], "password": body["password"]}), 200).data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}")
        self.assertEqual(self.call("get", "api_auth").data["email"], "carol@example.com")

        refreshed = self.assertStatus(self.call("post", "api_token_refresh", {"refresh": tokens["refresh_token"]}), 200).data
        self.assertEqual(
            set(refreshed), {"refresh_token", "refresh_token_expires", "access_token", "access_token_expires"})

        self.assertStatus(self.call("delete", "api_auth", {"refresh": refreshed["refresh_token"]}), 204)
        self.assertStatus(self.call("post", "api_token_refresh", {"refresh": refreshed["refresh_token"]}), 401)

    def test_registration_errors_name_the_field(self):
        self.client.force_authenticate(user=None)
        response = self.assertStatus(self.call("post", "api_auth", {"email": "alice@example.com"}), 400)
        self.assertTrue({"email", "password", "name"} <= set(response.data["errors"]))

    def test_unknown_measurements_are_minus_one(self):
        self.login(self.bob)
        data = self.call("get", "api_auth").data
        self.assertEqual((data["height"], data["weight"], data["user_portion"]), (-1, -1, -1))
        self.assertIsNone(data["birth_date"])
        self.assertIsNone(data["age"])
        self.assertEqual((data["follows_c"], data["followers_c"]), (0, 0))

    def test_profile_update(self):
        response = self.call("patch", "api_user", {"height": 180, "user_portion": 3, "fmc_token": "new", "age": 0})
        self.assertStatus(response, 200)
        self.assertEqual((response.data["height"], response.data["user_portion"]), (180.0, 3))
        self.assertStatus(self.call("patch", "api_user", {"height": 5}), 400)
        self.assertEqual(self.call("patch", "api_user", {"user_portion": -1}).data["user_portion"], -1)

    def test_password_change_needs_the_old_one(self):
        new = "Another-strong-1234!"
        self.assertStatus(self.call("patch", "api_user", {"password": new}), 400)
        self.assertStatus(self.call("patch", "api_user", {"password": new, "old_password": "wrong"}), 400)
        self.assertStatus(self.call("patch", "api_user", {"password": new, "old_password": "A-strong-pass-1234!"}), 200)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password(new))

    def test_other_users_show_the_public_profile(self):
        for params in ({"id": self.bob.id}, {"username": "bob"}):
            self.assertEqual(set(self.call("get", "api_user", **params).data), USER_SIMPLE_FIELDS)
        self.assertStatus(self.call("get", "api_user"), 400)
        self.assertStatus(self.call("get", "api_user", username="nobody"), 404)

    def test_delete_account(self):
        self.assertStatus(self.call("delete", "api_user"), 204)
        self.assertFalse(User.objects.filter(id=self.alice.id).exists())

    def test_search_hides_staff(self):
        make_user("bobby-admin", type=User.UserType.APP_ADMIN)
        result = self.call("get", "api_user_list", string="bob").data["result"]
        self.assertEqual([user["id"] for user in result], [self.bob.id])


class FollowTest(V1TestCase):
    def make_public(self, user):
        user.profile_type = User.ProfileType.PUBLIC
        user.save()

    def test_follow_public_profile(self):
        self.make_public(self.bob)
        self.assertStatus(self.call("post", "follow", user_id=self.bob.id), 201)
        self.assertStatus(self.call("post", "follow", user_id=self.bob.id), 400)
        followers = self.call("get", "user_followers_list", user_id=self.bob.id).data["result"]
        self.assertEqual([(user["id"], user["follows_c"]) for user in followers], [(self.alice.id, 1)])
        follows = self.call("get", "user_follows_list").data["result"]
        self.assertEqual([(user["id"], user["followers_c"]) for user in follows], [(self.bob.id, 1)])

        self.assertStatus(self.call("delete", "follow", user_follow_id=self.bob.id), 200)
        self.assertStatus(self.call("delete", "follow", user_follow_id=self.bob.id), 404)

    def test_private_profile_gets_a_request_that_can_be_accepted(self):
        sent = self.assertStatus(self.call("post", "follow", user_id=self.bob.id), 200)
        self.assertEqual(sent.data, {"message": "REQUEST_SENT"})
        self.assertStatus(self.call("post", "follow", user_id=self.bob.id), 400)
        self.assertStatus(self.call("get", "user_followers_list", user_id=self.bob.id), 403)

        request_id = FollowRequest.objects.get().id
        self.assertStatus(self.call("post", "follow_requests", id=request_id), 404)  # not the receiver

        self.login(self.bob)
        received = self.call("get", "follow_requests_list").data["result"]
        self.assertEqual(set(received[0]), {"id", "follower", "followed", "request_sent", "created_at"})
        self.assertEqual((received[0]["follower"]["id"], received[0]["request_sent"]), (self.alice.id, False))
        self.assertStatus(self.call("post", "follow_requests", id=request_id), 201)
        self.assertTrue(Follow.objects.filter(follower=self.alice, followed=self.bob).exists())
        self.assertFalse(FollowRequest.objects.exists())

        self.assertStatus(self.call("delete", "follow", user_follower_id=self.alice.id), 200)
        self.assertFalse(Follow.objects.exists())

    def test_requests_can_be_rejected_or_cancelled(self):
        FollowRequest.objects.create(follower=self.alice, followed=self.bob)
        first = FollowRequest.objects.get().id
        self.assertEqual(self.assertStatus(self.call("delete", "follow_requests", follow_id=self.bob.id), 200).data, {"id": first})
        FollowRequest.objects.create(follower=self.bob, followed=self.alice)
        self.assertStatus(self.call("delete", "follow_requests", follower_id=self.bob.id), 200)
        self.assertStatus(self.call("delete", "follow_requests", follower_id=self.bob.id), 404)
        self.assertStatus(self.call("delete", "follow_requests"), 400)

    def test_invalid_parameters(self):
        self.assertStatus(self.call("post", "follow"), 400)
        self.assertStatus(self.call("post", "follow", user_id=self.alice.id), 400)
        self.assertStatus(self.call("post", "follow", user_id=999999), 404)
        self.assertStatus(self.call("delete", "follow"), 400)
        self.assertStatus(self.call("delete", "follow", user_follow_id=1, user_follower_id=2), 400)

    def test_suggestions(self):
        FollowRequest.objects.create(follower=self.alice, followed=self.bob)
        followed = make_user("carl")
        Follow.objects.create(follower=self.alice, followed=followed)
        result = self.call("get", "users_to_follow_list").data
        self.assertEqual(result["_metadata"]["page_size"], 10)
        self.assertEqual([(item["user"]["id"], item["request_sent"], item["follower"]) for item in result["result"]],
                         [(self.bob.id, True, False)])


class GoalTest(V1TestCase):
    def test_goal_lifecycle(self):
        self.assertStatus(self.call("get", "goals"), 404)
        self.assertStatus(self.call("post", "goals", {}), 400)
        self.assertStatus(self.call("post", "goals", GOAL), 201)
        second = self.assertStatus(self.call("post", "goals", {**GOAL, "calories": 1800}), 201).data
        self.assertEqual(second["user"]["id"], self.alice.id)
        self.assertEqual(self.call("get", "goals").data["calories"], 1800)
        self.assertEqual(Goal.objects.filter(deleted_at=None).count(), 1)

        self.login(self.bob)
        self.assertStatus(self.call("delete", "goals"), 404)
        self.login(self.alice)
        self.assertStatus(self.call("delete", "goals"), 204)
        self.assertStatus(self.call("get", "goals"), 404)

    def test_ideal_weight_keeps_the_misspelled_names(self):
        data = self.assertStatus(self.call("get", "ideal_weight"), 200).data
        self.assertEqual(data, {"ideial_weigh_lower_limit": 53.47, "ideial_weigh_upper_limit": 71.96, "bmi": 20.76})
        self.login(self.bob)
        self.assertStatus(self.call("get", "ideal_weight"), 400)


class RecipeResourceTest(V1TestCase):
    def setUp(self):
        super().setUp()
        self.recipe = Recipe.objects.create(title="Soup", description="Hot", created_by=self.alice, source_rating=3)
        self.private = Recipe.objects.create(title="Secret", description="Shh", created_by=self.bob, is_public=False)
        Tag.objects.create(text="winter").recipes.add(self.recipe)
        IngredientQuantity.objects.create(
            recipe=self.recipe, ingredient=Ingredient.objects.create(name="Carrot"), quantity_original="2")

    def test_invalid_ids(self):
        self.assertBadIds(
            ("get", "api_recipe"), ("delete", "api_recipe"), ("post", "api_recipes_liked"), ("delete", "api_recipes_liked"),
            ("post", "api_recipes_saved"), ("delete", "api_recipes_saved"), ("get", "api_comment"), ("patch", "api_comment"),
            ("delete", "api_comment"), ("post", "api_comment_like"), ("delete", "api_comment_like"),
            ("get", "api_recipe_report"), ("patch", "api_recipe_report"), ("delete", "api_recipe_report"),
            ("get", "api_recipe_rating"), ("post", "api_recipe_rating"), ("delete", "api_recipe_rating"),
        )

    def test_create(self):
        body = {
            "title": "Cake", "description": "Sweet", "time": 30, "difficulty": "Easy", "tags": [{"text": "dessert"}],
            "preparation": [{"step": "1", "description": "Mix"}],
            "ingredients": [{"ingredient": {"name": "Carrot"}, "quantity_original": "1", "quantity_normalized": 1,
                             "units_normalized": "un"}],
            "nutrition_information": {key: 1 for key in (
                "energy_kcal", "energy_perc", "fat_g", "fat_perc", "saturates_g", "saturates_perc", "carbohydrates_g",
                "carbohydrates_perc", "sugars_g", "sugars_perc", "fiber_g", "protein_g", "protein_perc", "salt_g", "salt_perc")},
        }
        data = self.assertStatus(self.call("post", "api_recipe", body), 201).data
        self.assertEqual((data["created_by"]["id"], data["tags"][0]["text"]), (self.alice.id, "dessert"))
        self.assertEqual(data["ingredients"][0]["ingredient"]["name"], "Carrot")
        self.assertEqual(Ingredient.objects.filter(name="Carrot").count(), 1)
        self.assertStatus(self.call("post", "api_recipe", {}), 400)

    def test_filters_and_sorting(self):
        other = Recipe.objects.create(title="Pie", description="Warm", created_by=self.bob, verified=True)
        other.users_liked.add(self.bob)

        def ids(**params):
            return [recipe["id"] for recipe in self.assertStatus(self.call("get", "api_recipe_list", **params), 200).data["result"]]

        self.assertEqual(ids(), [self.recipe.id, other.id])
        self.assertEqual(ids(search_string="soup"), [self.recipe.id])
        self.assertEqual(ids(search_string=other.id), [other.id])
        self.assertEqual(ids(search_tag="winter"), [self.recipe.id])
        self.assertEqual(ids(ingredients="Carrot"), [self.recipe.id])
        self.assertEqual(ids(ingredients="Carrot,Leek"), [])
        self.assertEqual(ids(created_by=self.bob.id), [other.id])
        self.assertEqual(ids(by="VERIFIED"), [other.id])
        self.assertEqual(ids(by="LIKES"), [other.id, self.recipe.id])
        for by in ("DATE", "RANDOM", "SAVES", "CLASSIFICATION"):
            self.assertEqual(len(ids(by=by)), 2, by)
        self.assertStatus(self.call("get", "api_recipe_list", by="NOPE"), 400)

    def test_like_and_save(self):
        for route, flag, counter in (("api_recipes_liked", "liked", "likes"), ("api_recipes_saved", "saved", "saves")):
            with self.subTest(route=route):
                data = self.assertStatus(self.call("post", route, id=self.recipe.id), 201).data
                self.assertEqual((data[flag], data[counter]), (True, 1))
                listed = self.call("get", route).data["result"]
                self.assertEqual([recipe["id"] for recipe in listed], [self.recipe.id])
                self.assertEqual((listed[0][flag], listed[0]["created_by"]["type"]), (True, "Normal"))
                data = self.assertStatus(self.call("delete", route, id=self.recipe.id), 200).data
                self.assertEqual((data[flag], data[counter]), (False, 0))
                self.assertStatus(self.call("post", route, id=self.private.id), 404)
                self.assertStatus(self.call("get", route, user_id=self.bob.id), 403)

    def test_saved_recipes_limit(self):
        self.alice.saved_recipes.add(*[
            Recipe.objects.create(title=str(i), description="") for i in range(MAX_USER_NORMAL_SAVED_RECIPES)])
        response = self.assertStatus(self.call("post", "api_recipes_saved", id=self.recipe.id), 400)
        self.assertIn("RESOURCE_LIMIT", response.data["errors"])

    def test_created_and_background(self):
        created = self.call("get", "api_recipes_created").data["result"]
        self.assertEqual([recipe["id"] for recipe in created], [self.recipe.id])
        self.assertIn("preparation", created[0])
        self.alice.saved_recipes.add(self.recipe)
        background = self.assertStatus(self.call("get", "api_recipe_background"), 200).data
        self.assertEqual({key: len(value) for key, value in background.items()}, {"created_recipes": 1, "saved_recipes": 1})

    def test_comments(self):
        comment = self.assertStatus(self.call("post", "api_comment", {"text": "Nice"}, recipe_id=self.recipe.id), 201).data
        self.assertEqual((comment["user"]["id"], comment["recipe"]["id"], comment["likes"]), (self.alice.id, self.recipe.id, 0))
        self.assertStatus(self.call("post", "api_comment", {"text": ""}, recipe_id=self.recipe.id), 400)
        self.assertStatus(self.call("post", "api_comment", {"text": "x"}, recipe_id=self.private.id), 404)
        self.assertStatus(self.call("post", "api_comment", {"text": "x"}), 400)
        self.assertEqual(self.call("patch", "api_comment", {"text": "Very nice"}, id=comment["id"]).data["text"], "Very nice")
        self.assertEqual(self.assertStatus(self.call("post", "api_comment_like", id=comment["id"]), 201).data["likes"], 1)
        self.assertEqual(self.call("get", "api_comment", id=comment["id"]).data["likes"], 1)
        self.assertEqual(self.assertStatus(self.call("delete", "api_comment_like", id=comment["id"]), 200).data["likes"], 0)
        for params, expected in (({"recipe_id": self.recipe.id}, 1), ({"client_id": self.bob.id}, 0), ({}, 1)):
            self.assertEqual(self.call("get", "api_comment_list", **params).data["_metadata"]["total_items"], expected)

        self.login(self.bob)
        self.assertStatus(self.call("patch", "api_comment", {"text": "x"}, id=comment["id"]), 404)
        self.assertStatus(self.call("delete", "api_comment", id=comment["id"]), 404)
        self.login(self.alice)
        self.assertStatus(self.call("delete", "api_comment", id=comment["id"]), 204)

    def test_comments_on_private_recipes_are_hidden(self):
        hidden = Comment.objects.create(text="psst", recipe=self.private, user=self.bob)
        self.assertStatus(self.call("get", "api_comment", id=hidden.id), 404)
        self.assertEqual(self.call("get", "api_comment_list").data["result"], [])

    def test_ratings(self):
        self.assertEqual(self.assertStatus(self.call("post", "api_recipe_rating", {"rating": 4}, id=self.recipe.id), 201).data, 4.0)
        self.assertStatus(self.call("post", "api_recipe_rating", {"rating": 6}, id=self.recipe.id), 400)
        self.assertEqual(self.call("post", "api_recipe_rating", {"rating": 2}, id=self.recipe.id).data, 2.0)
        rating = RecipeRating.objects.get()
        self.assertEqual(self.call("get", "api_recipe_rating", id=rating.id).data["rating"], 2)
        self.assertEqual(len(self.call("get", "api_recipe_rating_list").data["result"]), 1)
        self.login(self.bob)
        self.assertStatus(self.call("get", "api_recipe_rating", id=rating.id), 404)
        self.assertStatus(self.call("delete", "api_recipe_rating", id=self.recipe.id), 404)
        self.login(self.alice)
        self.assertStatus(self.call("delete", "api_recipe_rating", id=self.recipe.id), 204)

    def test_reports(self):
        body = {"title": "Wrong", "message": "Typo", "type": "Detail", "status": "RESOLVED"}
        report = self.assertStatus(self.call("post", "api_recipe_report", body, recipe_id=self.recipe.id), 201).data
        self.assertEqual((report["status"], report["type"], report["user"]["id"]), ("PENDING", "Detail", self.alice.id))
        self.assertStatus(self.call("post", "api_recipe_report", body), 400)
        patched = self.assertStatus(self.call("patch", "api_recipe_report", {"title": "T", "status": "RESOLVED"}, id=report["id"]), 200).data
        self.assertEqual((patched["title"], patched["status"]), ("T", "PENDING"))
        self.assertEqual(self.call("get", "api_recipe_report", id=report["id"]).data["title"], "T")
        self.assertEqual(len(self.call("get", "api_recipe_report_list").data["result"]), 1)
        self.login(self.bob)
        for method in ("get", "patch", "delete"):
            self.assertStatus(self.call(method, "api_recipe_report", {}, id=report["id"]), 404)
        self.assertEqual(self.call("get", "api_recipe_report_list").data["result"], [])
        self.login(self.alice)
        self.assertStatus(self.call("delete", "api_recipe_report", id=report["id"]), 204)
        self.assertFalse(RecipeReport.objects.exists())


class CalendarTest(V1TestCase):
    def setUp(self):
        super().setUp()
        self.recipe = Recipe.objects.create(title="Soup", description="Hot", portion_lower=4, portion_units="pessoas")
        carrot = Ingredient.objects.create(name="Cenoura")
        IngredientQuantity.objects.create(recipe=self.recipe, ingredient=carrot, quantity_original="200 g",
                                          quantity_normalized=200, units_normalized="g")
        IngredientQuantity.objects.create(recipe=self.recipe, ingredient=Ingredient.objects.create(name="Sal"),
                                          quantity_original="q.b.", units_normalized="q.b.")
        self.entry = self.entry_for(self.alice, "2026-03-10T12:00:00Z")

    def entry_for(self, user, date, portion=2):
        return CalendarEntry.objects.create(recipe=self.recipe, user=user, portion=portion, realization_date=date)

    def test_crud(self):
        body = {"recipe": self.recipe.id, "portion": 3, "realization_date": "2026-03-11T20:00:00Z", "tag": "Dinner"}
        entry = self.assertStatus(self.call("post", "api_calendar", body), 201).data
        self.assertEqual((entry["recipe"]["title"], entry["tag"], entry["user"]), ("Soup", "Dinner", self.alice.id))
        patched = self.assertStatus(self.call("patch", "api_calendar", {"checked_done": True}, id=entry["id"]), 200).data
        self.assertEqual((patched["checked_done"], patched["portion"]), (True, 3))
        self.assertEqual(self.call("get", "api_calendar", id=entry["id"]).data["id"], entry["id"])
        self.assertStatus(self.call("delete", "api_calendar", id=entry["id"]), 204)

    def test_invalid_and_foreign(self):
        self.assertBadIds(("get", "api_calendar"), ("delete", "api_calendar"), ("patch", "api_calendar"))
        self.assertStatus(self.call("post", "api_calendar", {}), 400)
        secret = Recipe.objects.create(title="S", description="", created_by=self.bob, is_public=False)
        body = {"recipe": secret.id, "realization_date": "2026-03-11T20:00:00Z"}
        self.assertStatus(self.call("post", "api_calendar", body), 400)
        self.login(self.bob)
        for method in ("get", "patch", "delete"):
            self.assertStatus(self.call(method, "api_calendar", {}, id=self.entry.id), 404)

    def test_lists(self):
        self.entry_for(self.bob, "2026-03-10T12:00:00Z")
        later = self.entry_for(self.alice, "2026-03-12T12:00:00Z")
        self.assertEqual([e["id"] for e in self.call("get", "api_calendar_list").data["result"]], [self.entry.id, later.id])
        by_day = self.call("get", "api_calendar_list", date="2026-03-12T00:00:00Z").data
        self.assertEqual([e["id"] for e in by_day["result"]], [later.id])
        dated = self.call("get", "api_calendar_list", from_date="2026-03-10T00:00:00Z", to_date="2026-03-12T23:59:59Z").data
        self.assertEqual({day: [e["id"] for e in entries] for day, entries in dated["result"].items()},
                         {"2026-03-10": [self.entry.id], "2026-03-11": [], "2026-03-12": [later.id]})
        self.assertStatus(self.call("get", "api_calendar_list", date="10/03/2026"), 400)
        self.assertStatus(self.call("get", "api_calendar_list", from_date="2026-03-12", to_date="2026-03-10"), 400)

    def test_check_entries_in_bulk(self):
        foreign = self.entry_for(self.bob, "2026-03-10T12:00:00Z")
        self.assertStatus(self.call("patch", "api_calendar_list_check", {"checked_done": [self.entry.id, foreign.id]}), 200)
        self.entry.refresh_from_db()
        foreign.refresh_from_db()
        self.assertEqual((self.entry.checked_done, foreign.checked_done), (True, False))
        self.assertStatus(self.call("patch", "api_calendar_list_check", {"checked_removed": [self.entry.id]}), 200)
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.checked_done)
        self.assertStatus(self.call("patch", "api_calendar_list_check", {"checked_done": ["x"]}), 400)

    def test_ingredients_for_a_period(self):
        period = {"from_date": "2026-03-09T00:00:00Z", "to_date": "2026-03-13T00:00:00Z"}
        self.assertStatus(self.call("get", "api_calendar_ingredients_list", **period), 400)  # no portion chosen yet
        self.alice.user_portion = 2
        self.alice.save()
        Product.objects.create(title="cenoura", company="Continente", old_size="", bulk_price="1,50", bulk_unit="kg")

        items = self.assertStatus(self.call("get", "api_calendar_ingredients_list", **period), 200).data["result"]
        items = {item["ingredient"]["name"]: item for item in items}
        # The recipe serves 4 and the entry is for 2: half of 200 g, at 1.50 €/kg.
        carrot = items["Cenoura"]
        self.assertEqual((carrot["quantity"], carrot["units"], carrot["checked"] if "checked" in carrot else False), (100, "g", False))
        self.assertEqual((carrot["price"], carrot["ingredient_matched"]["title"]), (0.15, "cenoura"))
        self.assertEqual((items["Sal"]["quantity"], items["Sal"]["price"], items["Sal"]["ingredient_matched"]), (0, None, None))

        self.assertStatus(self.call("get", "api_calendar_ingredients_list"), 400)
        self.assertStatus(self.call("get", "api_calendar_ingredients_list", from_date="2026-03-13", to_date="2026-03-09"), 400)


class ShoppingListTest(V1TestCase):
    def setUp(self):
        super().setUp()
        self.carrot = Ingredient.objects.create(name="Cenoura")
        self.item = {"id": 0, "ingredient": {"id": self.carrot.id, "name": "Cenoura"}, "checked": False, "quantity": 2.0, "units": "un"}

    def create(self, name="Week", **params):
        return self.call("post", "api_shopping_list", {"name": name, "archived": False, "shopping_ingredients": [self.item]}, **params)

    def test_crud(self):
        created = self.assertStatus(self.create(), 201).data
        self.assertEqual((created["name"], created["user"], created["group"]), ("Week", self.alice.id, None))
        self.assertEqual(created["shopping_ingredients"][0]["ingredient"], {"id": self.carrot.id, "name": "Cenoura"})

        listed = self.assertStatus(self.call("get", "api_shopping_lists"), 200).data["result"]
        self.assertEqual([item["id"] for item in listed], [created["id"]])
        patched = self.call("patch", "api_shopping_list",
                            {"name": "Today", "shopping_ingredients": [{**self.item, "checked": True}]}, id=created["id"])
        self.assertStatus(patched, 200)
        self.assertEqual((patched.data["name"], [i["checked"] for i in patched.data["shopping_ingredients"]]), ("Today", [True]))
        self.assertEqual(ShoppingIngredient.objects.count(), 1)
        self.assertEqual(self.call("get", "api_shopping_list", id=created["id"]).data["name"], "Today")
        self.assertStatus(self.call("delete", "api_shopping_list", id=created["id"]), 204)

    def test_invalid_and_foreign(self):
        self.assertBadIds(("get", "api_shopping_list"), ("patch", "api_shopping_list"), ("delete", "api_shopping_list"))
        self.assertStatus(self.call("post", "api_shopping_list", {}), 400)
        self.item["ingredient"] = {"id": 1, "name": "Unobtainium"}
        self.assertStatus(self.create(), 400)
        self.assertFalse(ShoppingList.objects.exists())

        foreign = ShoppingList.objects.create(name="Bob's", user=self.bob)
        for method in ("get", "patch", "delete"):
            self.assertStatus(self.call(method, "api_shopping_list", {}, id=foreign.id), 404)

    def test_group_lists(self):
        group = Group.objects.create(name="Home", owner=self.bob)
        self.assertStatus(self.create(group_id=group.id), 404)
        group.users.add(self.alice)
        created = self.assertStatus(self.create(group_id=group.id), 201).data
        self.assertEqual((created["user"], created["group"]), (None, group.id))
        self.assertEqual(self.call("get", "api_shopping_lists").data["result"], [])
        self.assertEqual(len(self.call("get", "api_shopping_lists", group_id=group.id).data["result"]), 1)

    def test_active_list_limit(self):
        for i in range(MAX_USER_NORMAL_SHOPPING_LISTS):
            last = ShoppingList.objects.create(name=str(i), user=self.alice)
        self.assertStatus(self.create(), 400)
        self.assertStatus(self.call("patch", "api_shopping_list", {"archived": True}, id=last.id), 200)
        self.assertStatus(self.create(), 201)
        self.assertStatus(self.call("patch", "api_shopping_list", {"archived": False}, id=last.id), 400)


class GroupTest(V1TestCase):
    def setUp(self):
        super().setUp()
        self.group = Group.objects.create(name="Home", owner=self.alice)
        self.group.users.add(self.alice)

    def invite(self, user=None):
        return GroupInvite.objects.create(title="t", description="d", inviter=self.group, invited=user or self.bob)

    def test_crud(self):
        created = self.assertStatus(self.call("post", "api_group", {"name": "Work", "users": [self.bob.id]}), 201).data
        self.assertEqual((created["owner"], created["users"], created["admins"]), (self.alice.id, [self.alice.id], []))
        self.assertEqual(self.call("patch", "api_group", {"name": "Office"}, id=created["id"]).data["name"], "Office")
        self.assertEqual(len(self.call("get", "api_groups").data["result"]), 2)
        self.assertStatus(self.call("delete", "api_group", id=created["id"]), 204)

    def test_invalid_and_foreign(self):
        self.assertBadIds(("get", "api_group"), ("patch", "api_group"), ("delete", "api_group"),
                          ("patch", "api_group_invite"), ("delete", "api_group_invite"))
        self.assertStatus(self.call("post", "api_group", {}), 400)
        self.login(self.bob)
        for method in ("get", "patch", "delete"):
            self.assertStatus(self.call(method, "api_group", {"name": "x"}, id=self.group.id), 404)

        self.group.users.add(self.bob)  # a plain member reads but doesn't manage
        self.assertStatus(self.call("get", "api_group", id=self.group.id), 200)
        self.assertStatus(self.call("patch", "api_group", {"name": "x"}, id=self.group.id), 404)
        self.assertStatus(self.call("delete", "api_group", id=self.group.id), 404)

    def test_members(self):
        self.call("patch", "api_group", {"users": [self.alice.id, self.bob.id]}, id=self.group.id)
        self.assertTrue(GroupInvite.objects.filter(invited=self.bob, inviter=self.group).exists())
        self.group.users.add(self.bob)
        data = self.call("patch", "api_group", {"admins": [self.bob.id]}, id=self.group.id).data
        self.assertEqual(data["admins"], [self.bob.id])
        data = self.call("patch", "api_group", {"users": []}, id=self.group.id).data
        self.assertEqual((data["users"], data["admins"]), ([self.alice.id], []))

    def test_group_limit(self):
        for i in range(MAX_USER_NORMAL_GROUPS):
            Group.objects.create(name=str(i), owner=self.alice)
        self.assertStatus(self.call("post", "api_group", {"name": "One more"}), 400)

    def test_invites(self):
        body = {"title": "Join", "description": "Us", "inviter": self.group.id, "invited": self.bob.id}
        invite = self.assertStatus(self.call("post", "api_group_invite", body), 201).data
        self.assertEqual((invite["inviter"], invite["invited"]), (self.group.id, self.bob.id))
        self.assertStatus(self.call("post", "api_group_invite", body), 400)
        self.assertStatus(self.call("patch", "api_group_invite", id=invite["id"]), 404)  # not the invited one

        self.login(self.bob)
        self.assertEqual(len(self.call("get", "api_group_invites").data["result"]), 1)
        group = self.assertStatus(self.call("patch", "api_group_invite", id=invite["id"]), 200).data
        self.assertIn(self.bob.id, group["users"])
        self.assertFalse(GroupInvite.objects.exists())

        carl = make_user("carl")
        self.assertStatus(self.call("post", "api_group_invite", {**body, "invited": carl.id}), 400)  # only members who manage

    def test_decline_invite(self):
        invite = self.invite()
        self.login(self.bob)
        self.assertStatus(self.call("delete", "api_group_invite", id=invite.id), 204)
        self.assertFalse(self.group.users.filter(id=self.bob.id).exists())


class NotificationTest(V1TestCase):
    def setUp(self):
        super().setUp()
        self.mine = Notification.objects.create(title="Hi", message="m", to_user=self.alice, from_user=self.bob, type=1)
        self.newer = Notification.objects.create(title="Yo", message="m", to_user=self.alice)
        Notification.objects.filter(id=self.newer.id).update(created_at=timezone.now() + timedelta(hours=1))
        self.foreign = Notification.objects.create(title="No", message="m", to_user=self.bob)

    def test_read_and_mark_seen(self):
        listed = self.call("get", "api_notification_list").data["result"]
        self.assertEqual([item["id"] for item in listed], [self.newer.id, self.mine.id])
        self.assertEqual((listed[1]["from_user"]["id"], listed[1]["type"], listed[1]["recipe"]), (self.bob.id, 1, None))
        self.assertEqual(self.call("get", "api_notification", id=self.mine.id).data["title"], "Hi")
        self.assertTrue(self.assertStatus(self.call("patch", "api_notification", {"seen": True}, id=self.mine.id), 200).data["seen"])

    def test_bulk(self):
        ids = {"ids": [self.mine.id, self.foreign.id]}
        self.assertEqual(self.assertStatus(self.call("patch", "api_notification_list", ids), 200).data, ids)
        self.foreign.refresh_from_db()
        self.assertFalse(self.foreign.seen)
        self.assertStatus(self.call("delete", "api_notification_list", ids), 204)
        self.assertEqual(set(Notification.objects.values_list("id", flat=True)), {self.newer.id, self.foreign.id})
        self.assertStatus(self.call("patch", "api_notification_list", {}), 400)
        self.assertStatus(self.call("delete", "api_notification_list", {"ids": ["x"]}), 400)

    def test_invalid_and_foreign(self):
        self.assertBadIds(("get", "api_notification"), ("patch", "api_notification"), ("delete", "api_notification"))
        for method in ("get", "patch", "delete"):
            self.assertStatus(self.call(method, "api_notification", {}, id=self.foreign.id), 404)
        self.assertStatus(self.call("delete", "api_notification", id=self.mine.id), 204)

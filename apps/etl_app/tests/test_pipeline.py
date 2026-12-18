"""
The ETL from scraped page to database, offline: synthetic HTML instead of the live
sites, and real per-task SQLite files.
"""
import json
import logging
import os
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.db import connections
from django.test import SimpleTestCase, TransactionTestCase

from apps.common.constants import COMPANY_CONTINENTE, COMPANY_PINGO_DOCE
from apps.common.models import ProcessType
from apps.etl_app.etl.extract.ingredient.continente import main as extract_products
from apps.etl_app.etl.extract.recipe.continente import main as extract_recipes
from apps.etl_app.etl.extract.recipe.pingo_doce import main as extract_pingo_doce
from apps.etl_app.etl.load.ingredient.main import _load_ingredients
from apps.etl_app.etl.load.recipe.main import _load_recipes
from apps.etl_app.etl.transform.ingredient.continente.main import to_float
from apps.etl_app.etl.transform.ingredient.main import _transform_ingredients
from apps.etl_app.etl.transform.recipe.continente.functions import normalize_portion
from apps.etl_app.etl.transform.recipe.main import _transform_recipes
from apps.etl_app.functions import flatten_changes, start_db
from apps.etl_app.models import Issue, Task
from apps.etl_app.staging import models as staging
from apps.etl_app.staging.db import StagingError, discard_after, open_staging_db
from apps.etl_app.staging.router import EXTRACT_DB, STAGING_DBS
from apps.ingredient_app.models import Ingredient, IngredientAuditLog
from apps.recipe_app.models import Recipe, RecipeAuditLog
from apps.user_app.models import Company, User

FIXTURES = Path(__file__).parent / "fixtures"
EXTRACT_RECIPES = "apps.etl_app.etl.extract.recipe.continente.main"
logger = logging.getLogger("etl-tests")
logger.disabled = True


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def response(content, status_code=200):
    content = content if isinstance(content, bytes) else content.encode("utf-8")
    return SimpleNamespace(content=content, text=content.decode("utf-8", "replace"), status_code=status_code)


class StagingTestCase(TransactionTestCase):
    databases = {"default", *STAGING_DBS}
    company_name = COMPANY_CONTINENTE

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for alias in STAGING_DBS:
            self.addCleanup(self._restore, alias, connections[alias].settings_dict["NAME"])

        targets = {
            "apps.etl_app.etl.transform.recipe.continente.main.TRANSFORM_CONTINENTE_RECIPES_DB": "t_recipes",
            "apps.etl_app.etl.transform.ingredient.continente.main.TRANSFORM_CONTINENTE_INGREDIENTS_DB": "t_products",
            f"{EXTRACT_RECIPES}.CONTINENTE_RECIPES_IMAGES_FOLDER": "images",
            "apps.etl_app.etl.extract.ingredient.continente.main.CONTINENTE_INGREDIENTS_IMAGES_FOLDER": "images",
            "apps.etl_app.etl.extract.recipe.pingo_doce.main.extract_recipe_pingo_doce": "e_pingo_doce",
        }
        for target, folder in targets.items():
            self.start_patch(target, os.path.join(self.tmp.name, folder))
        self.start_patch("apps.etl_app.etl.common.images.http_get", lambda *a, **k: response(b"image bytes"))
        self.uploads = []
        self.start_patch("apps.common.functions.send_image_to_firebase", lambda data, path: self.uploads.append(path))
        # Nothing talks to Firebase to sign image URLs either
        self.start_patch("apps.recipe_app.models.signed_image_url", lambda path: path)

        self.account = User.objects.create(name="Shop", email="shop@example.com", type=User.UserType.COMPANY)
        self.staff = User.objects.create(name="Staff", email="staff@example.com", type=User.UserType.APP_STAFF)
        self.company = Company.objects.create(
            name=self.company_name, imgs_bucket="bucket", user_account=self.account,
            processes=[ProcessType.RECIPES, ProcessType.INGREDIENTS])

    def start_patch(self, target, value):
        patcher = patch(target, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _restore(alias, name):
        connections[alias].close()
        connections.settings[alias]["NAME"] = connections[alias].settings_dict["NAME"] = name

    def make_task(self, type, process, parent=None):
        task = Task.objects.create(company=self.company, type=type, process=process, parent_task=parent)
        Task.objects.filter(pk=task.pk).update(status=Task.Status.RUNNING)
        task.refresh_from_db()
        return task

    def run_step(self, step, type, process, parent):
        task = self.make_task(type, process, parent)
        step(logger, task, False)
        task.refresh_from_db()
        self.assertFalse(list(Issue.objects.filter(task=task, type="ERROR").values_list("message", "stack_trace")))
        self.assertEqual(task.status, Task.Status.FINISHED)
        return task


class StagingDatabaseTest(StagingTestCase):
    def test_resuming_keeps_ids_in_step_with_the_task(self):
        path = os.path.join(self.tmp.name, "db.sql")
        open_staging_db(EXTRACT_DB, path, staging.CONTINENTE_RECIPE_MODELS)
        for i in range(5):
            staging.ContinenteTag.objects.create(text=str(i))
        discard_after(staging.ContinenteTag, 2)
        self.assertEqual(staging.ContinenteTag.objects.create(text="again").id, 3)

    def test_reset_empties_the_file_and_resume_keeps_it(self):
        task = self.make_task(Task.TaskType.EXTRACT, ProcessType.RECIPES)
        for reset, expected in ((True, 0), (False, 1), (True, 0)):
            start_db(task, staging.CONTINENTE_RECIPE_MODELS, self.tmp.name, reset=reset)
            self.assertEqual(staging.ContinenteTag.objects.count(), expected)
            staging.ContinenteTag.objects.get_or_create(text="x")

    def test_a_missing_parent_file_stops_the_task(self):
        with self.assertRaises(StagingError):
            _transform_recipes(logger, self.make_task(Task.TaskType.TRANSFORM, ProcessType.RECIPES), False)

    def test_migrate_leaves_the_staging_files_alone(self):
        path = os.path.join(self.tmp.name, "db.sql")
        open_staging_db(EXTRACT_DB, path, staging.CONTINENTE_RECIPE_MODELS)
        call_command("migrate", database=EXTRACT_DB, verbosity=0)
        with sqlite3.connect(path) as db:
            tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("recipe_app_recipe", tables)
        self.assertIn("recipe", tables)


class RecipePipelineTest(StagingTestCase):
    link = "https://feed.continente.pt/receitas/arroz"

    def extract(self, html):
        task = self.make_task(Task.TaskType.EXTRACT, ProcessType.RECIPES)
        task = start_db(task, staging.CONTINENTE_RECIPE_MODELS, os.path.join(self.tmp.name, "e_recipes"), reset=True)

        def get(url, **kwargs):
            return response(json.dumps({"rating_data": 4.5})) if "/rating/" in url else response(html)

        with patch(f"{EXTRACT_RECIPES}.http_get", get):
            extract_recipes.extract_recipe_data(logger, task, self.link)
        return task

    def load(self, html):
        extracted = self.extract(html)
        transformed = self.run_step(_transform_recipes, Task.TaskType.TRANSFORM, ProcessType.RECIPES, extracted)
        return self.run_step(_load_recipes, Task.TaskType.LOAD, ProcessType.RECIPES, transformed)

    def test_extract_reads_every_section_of_the_page(self):
        self.extract(fixture("continente_recipe.html"))
        recipe = staging.ContinenteRecipe.objects.get()
        self.assertEqual(
            (recipe.title, recipe.description, recipe.time, recipe.difficulty, recipe.portion, recipe.rating),
            ("Arroz de Teste", "Um prato simples .", "25 min", "Fácil", "4 porções", 4.5))
        self.assertEqual(recipe.video_link, "https://video.test/1")
        self.assertEqual([(p["section"], p["step"]) for p in recipe.preparation], [("main", "1"), ("Molho", "1")])
        self.assertEqual(recipe.nutrition_information.fat_g, "35.0")
        self.assertEqual([t.text for t in recipe.useful_tools.all()], ["Tacho", "Colher"])
        self.assertEqual(list(recipe.ingredients.values_list("text", "section")),
                         [("200 g de arroz", "main"), ("25 g de manteiga", "Molho")])
        self.assertEqual([t.text for t in recipe.tags.all()], ["Acompanhamentos"])
        self.assertTrue(os.path.exists(recipe.image))

    def test_new_recipe_reaches_the_database(self):
        task = self.load(fixture("continente_recipe.html"))
        recipe = Recipe.objects.get()
        self.assertEqual((recipe.title, recipe.time, recipe.portion_lower), ("Arroz de Teste", 25, 4))
        self.assertEqual(recipe.created_by, self.account)
        self.assertEqual(recipe.nutrition_information.energy_perc, 25.0)
        self.assertEqual(recipe.preparation.count(), 2)
        self.assertEqual(recipe.useful_tools.count(), 2)
        butter = recipe.ingredients.get(ingredient__name__contains="manteiga")
        self.assertEqual((butter.quantity_normalized, butter.units_normalized), (25.0, "g"))
        self.assertEqual(self.uploads, [recipe.image])
        log = RecipeAuditLog.objects.get()
        self.assertEqual((log.type, log.task, log.recipe), (RecipeAuditLog.Type.Create, task, recipe))
        self.assertEqual(json.loads(log.new_value)["title"], "Arroz de Teste")

    def test_loading_again_only_audits_real_changes(self):
        self.load(fixture("continente_recipe.html"))
        RecipeAuditLog.objects.get().accept(changed_by=self.staff)

        self.load(fixture("continente_recipe.html"))
        self.assertEqual(RecipeAuditLog.objects.count(), 1)
        self.assertTrue(Recipe.objects.get().verified)

        changed = (fixture("continente_recipe.html").replace("Arroz de Teste", "Arroz Novo")
                   .replace("Colher", "Garfo").replace("200 g de arroz", "300 g de arroz"))
        self.load(changed)
        recipe = Recipe.objects.get()
        self.assertEqual(recipe.title, "Arroz Novo")
        self.assertFalse(recipe.verified)
        updates = {log.field: log for log in RecipeAuditLog.objects.filter(type=RecipeAuditLog.Type.Update)}
        self.assertEqual(set(updates), {"title", "image", "useful_tools", "ingredients"})
        self.assertEqual((updates["title"].old_value, updates["title"].new_value), ("Arroz de Teste", "Arroz Novo"))
        self.assertEqual(updates["useful_tools"].sub_type, RecipeAuditLog.SubType.Update)

        # Accepting everything verifies the recipe again
        for log in updates.values():
            log.accept(changed_by=self.staff)
        self.assertTrue(Recipe.objects.get().verified)

    def test_recipe_gone_from_the_site_is_audited(self):
        gone = Recipe.objects.create(title="Old", created_by=self.account, source_link="https://old")
        mine = Recipe.objects.create(title="Mine", created_by=self.staff, source_link="https://mine")
        self.load(fixture("continente_recipe.html"))
        deleted = RecipeAuditLog.objects.filter(type=RecipeAuditLog.Type.Delete)
        self.assertEqual([log.recipe for log in deleted], [gone])
        self.assertTrue(Recipe.objects.filter(pk__in=[gone.pk, mine.pk]).count() == 2)


class IngredientPipelineTest(StagingTestCase):
    link = "https://www.continente.pt/produto/bolachas-123.html"

    def load(self, html):
        extracted = self.make_task(Task.TaskType.EXTRACT, ProcessType.INGREDIENTS)
        extracted = start_db(
            extracted, staging.CONTINENTE_PRODUCT_MODELS, os.path.join(self.tmp.name, "e_products"), reset=True)
        driver = SimpleNamespace(get=lambda url: None, current_url=self.link, page_source=html)
        extract_products.extract_ingredient_data(logger, extracted, driver, self.link, sleep_time=0)
        transformed = self.run_step(
            _transform_ingredients, Task.TaskType.TRANSFORM, ProcessType.INGREDIENTS, extracted)
        return self.run_step(_load_ingredients, Task.TaskType.LOAD, ProcessType.INGREDIENTS, transformed)

    def test_new_ingredient_reaches_the_database(self):
        self.load(fixture("continente_product.html"))
        ingredient = Ingredient.objects.get()
        self.assertEqual((ingredient.title, ingredient.brand, ingredient.category),
                         ("Bolachas de Teste", "Marca", ["Mercearia", "Bolachas"]))
        self.assertEqual((ingredient.portions, ingredient.portion_size, ingredient.portion_unit), (6, 30, "gr"))
        self.assertEqual((ingredient.portion_price, ingredient.bulk_price, ingredient.bulk_unit), (1.29, "7,17", "kg"))
        self.assertEqual(ingredient.size_type, Ingredient.SizeType.PACKAGE)
        self.assertEqual(ingredient.about_the_product, "Feitas no forno.")
        self.assertEqual([t.text for t in ingredient.tags.all()], ["sem_gluten"])
        self.assertEqual(ingredient.images.count(), 2)
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(IngredientAuditLog.objects.get().type, IngredientAuditLog.Type.Create)
        self.assertFalse(ingredient.verified)

    def test_changes_are_audited_until_accepted(self):
        self.load(fixture("continente_product.html"))
        self.load(fixture("continente_product.html"))
        created = IngredientAuditLog.objects.get()
        created.accept(changed_by=self.staff)
        self.assertTrue(Ingredient.objects.get().verified)

        for price in ("1,49€", "1,59€"):  # a second change refreshes the open entry
            self.load(fixture("continente_product.html").replace("1,29€", price))
        update = IngredientAuditLog.objects.get(type=IngredientAuditLog.Type.Update)
        self.assertEqual((update.field, update.new_value), ("portion_price", "1.59"))
        ingredient = Ingredient.objects.get()
        self.assertEqual((ingredient.portion_price, ingredient.verified), (1.59, False))

        update.accept(changed_by=self.staff)
        self.assertTrue(Ingredient.objects.get().verified)
        update.unaccept(changed_by=self.staff)
        self.assertFalse(Ingredient.objects.get().verified)
        self.assertEqual(list(update.status_history.order_by("id").values_list("status", flat=True)),
                         ["REVIEWED", "ACCEPTED", "UNREVIEWED", "UNACCEPTED"])

    def test_ingredient_gone_from_the_site_is_audited(self):
        gone = Ingredient.objects.create(title="Old", company=COMPANY_CONTINENTE, source_link="https://old")
        Ingredient.objects.create(title="Other shop", company="other", source_link="https://other")
        self.load(fixture("continente_product.html"))
        deleted = IngredientAuditLog.objects.filter(type=IngredientAuditLog.Type.Delete)
        self.assertEqual([log.ingredient for log in deleted], [gone])


class PingoDoceExtractTest(StagingTestCase):
    company_name = COMPANY_PINGO_DOCE

    def test_extracts_links_and_recipes(self):
        link = "https://pingo.test/receitas/sopa"
        listing = json.dumps({"data": {"total": 1, "html": f'<a href="{link}"><img src="https://img.test/s-240x191.jpg"></a>'}})

        def get(url, **kwargs):
            if "pd-ajax" in url:
                return response(listing)
            return response(b"image") if "img.test" in url else response(fixture("pingo_doce_recipe.html"))

        uploads = []
        module = "apps.etl_app.etl.extract.recipe.pingo_doce.main"
        task = self.make_task(Task.TaskType.EXTRACT, ProcessType.RECIPES)
        with patch(f"{module}.http_get", get), \
             patch(f"{module}.send_image_to_firebase", lambda data, path: uploads.append(path)):
            getattr(extract_pingo_doce, "__extract_pingo_doce")(logger, task)

        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.FINISHED)
        recipe = staging.PingoDoceRecipe.objects.get()
        self.assertEqual((recipe.title, recipe.time, recipe.difficulty, recipe.portion, recipe.source_link),
                         ("Sopa de Teste", "30 min", "Média", "4", link))
        self.assertEqual(list(recipe.ingredients.values_list("ingredient__name", "quantity_original")),
                         [("Cenoura", "2 unid."), ("Sal", "")])
        self.assertEqual((recipe.nutrition_information.energia, recipe.nutrition_information.energia_perc,
                          recipe.nutrition_information.proteina), ("120 kcal", "6%", "3 g"))
        self.assertEqual([t.title for t in recipe.tags.all()], ["Sopas"])
        self.assertEqual(uploads, [recipe.img_source])


class EtlHelperTest(SimpleTestCase):
    def test_normalize_portion(self):
        for raw, expected in (
            ("4 pessoas", (4, None, "pessoas")), ("4-6 pessoas", (4, 6, "pessoas")),
            ("4 - 6 porções", (4, 6, "porções")), ("1 porção", (1, None, "porção")),
            ("muitas", (None, None, "pessoas")), (None, (None, None, "pessoas")),
        ):
            self.assertEqual(normalize_portion(logger, raw), expected)

    def test_to_float(self):
        for raw, expected in (("1,29", 1.29), ("1.299,50", 1299.5), ("0.5", 0.5), (3, 3.0), ("", None), (None, None)):
            self.assertEqual(to_float(raw), expected)

    def test_flatten_changes(self):
        self.assertEqual(flatten_changes([{"updated": {"field": "a", "old": 1, "new": 2}}]), (1, 2, "Update"))
        self.assertEqual(flatten_changes([{"created": "x"}]), (None, "x", "Create"))
        self.assertEqual(flatten_changes([{"deleted": "x"}, {"deleted": "y"}]), (["x", "y"], [], "Delete"))
        self.assertEqual(flatten_changes([{"deleted": "x"}, {"created": "y"}]), ("x", "y", "Update"))

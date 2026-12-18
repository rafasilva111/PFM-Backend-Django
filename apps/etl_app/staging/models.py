"""
Staging tables of the ETL: what the scrapers extracted and what the transform step
normalized, before the load step writes it to the real models.

Text columns are TextFields because scraped values have no known length. Table and
column names match the files written before these were Django models, so those can
still be read. Every model is stored in the alias named by ``staging_db``.
"""

from django.db import models
from django.utils import timezone

from apps.etl_app.staging.router import EXTRACT_DB, TRANSFORM_DB


def _text(**kwargs):
    return models.TextField(**kwargs)


def _optional():
    return models.TextField(null=True, default=None)


class ExtractModel(models.Model):
    staging_db = EXTRACT_DB

    class Meta:
        abstract = True


class TransformModel(models.Model):
    staging_db = TRANSFORM_DB

    class Meta:
        abstract = True


class RecipeBase(models.Model):
    """Columns every recipe staging table shares."""
    company = _text()
    title = _text()
    description = _text()
    difficulty = _optional()
    preparation = models.JSONField(default=list)
    created_date = models.DateTimeField(default=timezone.now)
    updated_date = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True


class TagBase(models.Model):
    text = _text(unique=True)

    class Meta:
        abstract = True


class LinkBase(models.Model):
    """A page of search results a product or recipe link was found on."""
    link = _text()
    page = _text()
    base_search_link = _text()

    class Meta:
        abstract = True


class IngredientBase(models.Model):
    """Columns the ingredient staging tables share."""
    title = _text(default="")
    brand = _text(default="")
    description = _text(default="")

    class Meta:
        abstract = True


# === Extract / recipes / Continente ===========================================

class ContinenteNutrition(ExtractModel):
    energy_kcal = _text()
    fat_g = _text()
    saturates_g = _text()
    carbohydrates_g = _text()
    sugars_g = _text()
    protein_g = _text()
    salt_g = _text()
    fiber_g = _text()

    class Meta:
        db_table = "nutrition_information"


class ContinenteRecipeTag(ExtractModel):
    tag = models.ForeignKey("ContinenteTag", on_delete=models.CASCADE)
    recipe = models.ForeignKey("ContinenteRecipe", on_delete=models.CASCADE)

    class Meta:
        db_table = "tag_recipe_through"


class ContinenteTag(ExtractModel, TagBase):
    class Meta:
        db_table = "tag"


class ContinenteRecipe(ExtractModel, RecipeBase):
    image = _optional()
    video_link = _optional()
    portion = _optional()
    time = _optional()
    nutrition_information = models.ForeignKey(
        ContinenteNutrition, related_name="recipe", null=True, on_delete=models.CASCADE)
    rating = models.FloatField(null=True)
    link = _optional()
    tags = models.ManyToManyField(ContinenteTag, through=ContinenteRecipeTag, related_name="recipes")

    class Meta:
        db_table = "recipe"


class ContinenteRecipeIngredient(ExtractModel):
    text = _text()
    section = _text(default="main")
    recipe = models.ForeignKey(ContinenteRecipe, related_name="ingredients", on_delete=models.CASCADE)

    class Meta:
        db_table = "ingredient"


class ContinenteUsefulTool(ExtractModel):
    text = _text()
    recipe = models.ForeignKey(ContinenteRecipe, related_name="useful_tools", on_delete=models.CASCADE)

    class Meta:
        db_table = "useful_tool"


class ContinenteRecipeLink(ExtractModel):
    reference_id = _text()
    title = _text()
    link = _text()
    category = _text()
    author = _optional()
    author_img_url = _optional()
    time = _text()
    difficulty = _text()
    rating = models.FloatField(null=True)
    image = _optional()

    class Meta:
        db_table = "recipe_links"


CONTINENTE_RECIPE_MODELS = [
    ContinenteNutrition, ContinenteTag, ContinenteRecipe, ContinenteRecipeTag,
    ContinenteRecipeIngredient, ContinenteUsefulTool, ContinenteRecipeLink,
]


# === Extract / ingredients / Continente =======================================

class ContinenteProductTag(ExtractModel):
    title = _text(unique=True)

    class Meta:
        db_table = "tag"


class ContinenteProductTagged(ExtractModel):
    tag = models.ForeignKey(ContinenteProductTag, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ContinenteProduct", on_delete=models.CASCADE)

    class Meta:
        db_table = "tag_ingredient_through"


class ContinenteProduct(ExtractModel, IngredientBase):
    link = _text(default="")
    category = _text(default="")

    # Size and money
    size = _text(default="")
    price_per_unit = _text(default="")
    price_bulk = _text(default="")
    bulk_unit = _text(default="")

    # Tabs of the product page
    about_the_product = _text(default="")
    caracteristics = _text(default="")
    other_information = _text(default="")
    nutrition_information = _text(default="")
    legal_info = _text(default="")

    tags = models.ManyToManyField(ContinenteProductTag, through=ContinenteProductTagged, related_name="ingredients")

    class Meta:
        db_table = "ingredient"


class ContinenteProductImage(ExtractModel):
    source_path = _text(default="", unique=True)
    path = _text(default="")
    ingredient = models.ForeignKey(ContinenteProduct, related_name="images", null=True, on_delete=models.CASCADE)

    class Meta:
        db_table = "image"


class ContinenteProductLink(ExtractModel, LinkBase):
    category = _text()

    class Meta:
        db_table = "ingredient_link"


CONTINENTE_PRODUCT_MODELS = [
    ContinenteProductTag, ContinenteProduct, ContinenteProductTagged,
    ContinenteProductImage, ContinenteProductLink,
]


# === Extract / recipes / Pingo Doce ===========================================

class PingoDoceNutrition(ExtractModel):
    energia = _text(default="")
    energia_perc = _text(default="")
    gordura = _text(default="")
    gordura_perc = _text(default="")
    gordura_saturada = _text(default="")
    gordura_saturada_perc = _text(default="")
    hidratos_carbonos = _text(default="")
    hidratos_carbonos_perc = _text(default="")
    hidratos_carbonos_acucares = _text(default="")
    hidratos_carbonos_acucares_perc = _text(default="")
    fibra = _text(default="")
    fibra_perc = _text(default="")
    proteina = _text(default="")
    proteina_perc = _text(default="")

    class Meta:
        db_table = "nutrition_information"


class PingoDoceTag(ExtractModel):
    title = _text(unique=True)

    class Meta:
        db_table = "tag"


class PingoDoceRecipeTag(ExtractModel):
    tag = models.ForeignKey(PingoDoceTag, on_delete=models.CASCADE)
    recipe = models.ForeignKey("PingoDoceRecipe", on_delete=models.CASCADE)

    class Meta:
        db_table = "tag_recipe_through"


class PingoDoceRecipe(ExtractModel, RecipeBase):
    img_source = _optional()
    portion = _optional()
    time = _optional()
    nutrition_information = models.ForeignKey(
        PingoDoceNutrition, related_name="recipe", null=True, on_delete=models.CASCADE)
    source_rating = _optional()  # scraped text, e.g. "Seja o primeiro a avaliar"
    source_link = _optional()
    tags = models.ManyToManyField(PingoDoceTag, through=PingoDoceRecipeTag, related_name="recipes")

    class Meta:
        db_table = "recipe"


class PingoDoceIngredient(ExtractModel):
    name = _text(unique=True)

    class Meta:
        db_table = "ingredient"


class PingoDoceIngredientQuantity(ExtractModel):
    ingredient = models.ForeignKey(PingoDoceIngredient, related_name="quantities", on_delete=models.CASCADE)
    recipe = models.ForeignKey(PingoDoceRecipe, related_name="ingredients", on_delete=models.CASCADE)
    quantity_original = _text()

    class Meta:
        db_table = "recipe_ingredient_quantity"


class PingoDoceRecipeLink(ExtractModel, LinkBase):
    image_link = _text()

    class Meta:
        db_table = "recipe_links"


PINGO_DOCE_RECIPE_MODELS = [
    PingoDoceNutrition, PingoDoceTag, PingoDoceRecipe, PingoDoceRecipeTag,
    PingoDoceIngredient, PingoDoceIngredientQuantity, PingoDoceRecipeLink,
]


# === Transform / recipes ======================================================

class TransformedNutrition(TransformModel):
    energy_kcal = _text()
    energy_perc = _text()
    fat_g = _text()
    fat_perc = _text()
    saturates_g = _text()
    saturates_perc = _text()
    carbohydrates_g = _text()
    carbohydrates_perc = _text()
    sugars_g = _text()
    sugars_perc = _text()
    fiber_g = _text()
    protein_g = _text()
    protein_perc = _text()
    salt_g = _text()
    salt_perc = _text()

    class Meta:
        db_table = "nutrition_information"


class TransformedTag(TransformModel, TagBase):
    class Meta:
        db_table = "tag"


class TransformedRecipeTag(TransformModel):
    tag = models.ForeignKey(TransformedTag, on_delete=models.CASCADE)
    recipe = models.ForeignKey("TransformedRecipe", on_delete=models.CASCADE)

    class Meta:
        db_table = "tag_recipe_through"


class TransformedRecipe(TransformModel, RecipeBase):
    image = _optional()
    video_link = _optional()
    portion_lower = models.IntegerField(null=True)
    portion_upper = models.IntegerField(null=True)
    portion_units = _optional()
    time = models.IntegerField(null=True)
    time_units = _optional()
    valid = models.BooleanField(default=True)
    nutrition_information = models.ForeignKey(
        TransformedNutrition, related_name="recipe", null=True, on_delete=models.CASCADE)
    source_rating = models.FloatField(null=True)
    source_link = _optional()
    tags = models.ManyToManyField(TransformedTag, through=TransformedRecipeTag, related_name="recipes")

    class Meta:
        db_table = "recipe"


class TransformedRecipeIngredient(TransformModel):
    name = _optional()

    class Meta:
        db_table = "ingredient"


class TransformedIngredientQuantity(TransformModel):
    quantity_original = _text()
    quantity_tempered = _text()
    quantity_normalized = models.FloatField(null=True)
    units_normalized = _optional()
    extra_quantity = models.FloatField(null=True)
    extra_units = _optional()
    ingredient = models.ForeignKey(TransformedRecipeIngredient, related_name="quantities", on_delete=models.CASCADE)
    recipe = models.ForeignKey(TransformedRecipe, related_name="ingredients", on_delete=models.CASCADE)
    ai = models.BooleanField(default=False)

    class Meta:
        db_table = "ingredient_quantity"


class TransformedUsefulTool(TransformModel):
    text = _text()
    recipe = models.ForeignKey(TransformedRecipe, related_name="useful_tools", on_delete=models.CASCADE)

    class Meta:
        db_table = "useful_tool"


TRANSFORMED_RECIPE_MODELS = [
    TransformedNutrition, TransformedTag, TransformedRecipe, TransformedRecipeTag,
    TransformedRecipeIngredient, TransformedIngredientQuantity, TransformedUsefulTool,
]


# === Transform / ingredients ==================================================

class TransformedProductTag(TransformModel, TagBase):
    class Meta:
        db_table = "tag"


class TransformedProductTagged(TransformModel):
    tag = models.ForeignKey(TransformedProductTag, on_delete=models.CASCADE)
    ingredient = models.ForeignKey("TransformedProduct", on_delete=models.CASCADE)

    class Meta:
        db_table = "tag_ingredient_through"


class TransformedProduct(TransformModel, IngredientBase):
    source_link = _text(default="")
    company = _text()
    category = models.JSONField(default=None, null=True)

    # Size and price
    old_size = _text()
    size = _optional()
    size_type = _optional()
    portions = models.FloatField(null=True)
    portion_size = models.FloatField(null=True)
    portion_unit = _optional()
    portion_price = models.FloatField(null=True)
    bulk_price = _optional()
    bulk_unit = _optional()
    minimum_size_for_bulk = _optional()

    # Tabs of the product page
    about_the_product = _optional()
    caracteristics = _optional()
    other_information = _optional()
    nutrition_information = _optional()
    legal_info = _optional()

    is_valid = models.BooleanField(default=False)
    tags = models.ManyToManyField(TransformedProductTag, through=TransformedProductTagged, related_name="ingredients")

    class Meta:
        db_table = "ingredient"


class TransformedProductImage(TransformModel):
    path = _text(unique=True)
    ingredient = models.ForeignKey(TransformedProduct, related_name="images", null=True, on_delete=models.CASCADE)

    class Meta:
        db_table = "image"


TRANSFORMED_PRODUCT_MODELS = [
    TransformedProductTag, TransformedProduct, TransformedProductTagged, TransformedProductImage,
]

"""Writes one transformed recipe to the real recipe tables."""

from django.db import transaction

from apps.etl_app.etl.common.images import storage_path, upload_image
from apps.etl_app.etl.load.functions import record_changes, write_audit_log
from apps.etl_app.functions import add_many_to_many, sync_related, update_simple_fields
from apps.recipe_app.models import (
    Ingredient, IngredientQuantity, NutritionInformation, Preparation, Recipe, RecipeAuditLog, Tag, UsefulTool,
)
from apps.recipe_app.serializers import RecipeSerializer

SIMPLE_FIELDS = [
    "title", "description", "difficulty",
    "portion_lower", "portion_upper", "portion_units",
    "time", "time_units",
    "source_rating", "video_link",
]
QUANTITY_FIELDS = ["quantity_original", "quantity_normalized", "units_normalized", "extra_quantity", "extra_units"]
NUTRITION_FIELDS = [
    "energy_kcal", "energy_perc", "fat_g", "fat_perc", "saturates_g", "saturates_perc",
    "carbohydrates_g", "carbohydrates_perc", "sugars_g", "sugars_perc", "fiber_g",
    "protein_g", "protein_perc", "salt_g", "salt_perc",
]


def recipe_snapshot(recipe):
    """The recipe as stored in its Create and Delete audit logs."""
    return RecipeSerializer(Recipe.objects.get(pk=recipe.pk)).data


def staged_fields(recipe_t):
    fields = {field: getattr(recipe_t, field) for field in SIMPLE_FIELDS}
    fields["image"] = storage_path(recipe_t.company, "recipes", recipe_t.image) if recipe_t.image else None
    return fields


def staged_nutrition(recipe_t):
    nutrition = recipe_t.nutrition_information
    return {field: float(getattr(nutrition, field)) for field in NUTRITION_FIELDS} if nutrition else None


def staged_preparation(recipe_t):
    return [
        {"section": item.get("section"), "step": str(item["step"]), "description": item.get("description") or ""}
        for item in recipe_t.preparation or []
    ]


def staged_quantities(recipe_t):
    return [
        {"name": quantity.ingredient.name, **{field: getattr(quantity, field) for field in QUANTITY_FIELDS}}
        for quantity in recipe_t.ingredients.select_related("ingredient")
    ]


def _create_quantity(recipe, item):
    ingredient, _ = Ingredient.objects.get_or_create(name=item["name"])
    IngredientQuantity.objects.create(
        recipe=recipe, ingredient=ingredient, **{field: item[field] for field in QUANTITY_FIELDS})


def create_recipe(logger, task, recipe_t):
    """Creates the recipe with everything related and its Create audit log, in one transaction."""
    with transaction.atomic():
        nutrition = staged_nutrition(recipe_t)
        recipe = Recipe.objects.create(
            created_by=task.company.user_account,
            source_link=recipe_t.source_link,
            nutrition_information=NutritionInformation.objects.create(**nutrition) if nutrition else None,
            **staged_fields(recipe_t),
        )
        add_many_to_many([{"text": tag.text} for tag in recipe_t.tags.all()], Tag, "text", recipe.tags)
        add_many_to_many(
            [{"text": tool.text} for tool in recipe_t.useful_tools.all()], UsefulTool, "text", recipe.useful_tools)
        Preparation.objects.bulk_create(
            Preparation(recipe=recipe, **item) for item in staged_preparation(recipe_t))
        for item in staged_quantities(recipe_t):
            _create_quantity(recipe, item)
        write_audit_log(RecipeAuditLog, recipe, task, RecipeAuditLog.Type.Create, snapshot=recipe_snapshot(recipe))
    if recipe.image:
        upload_image(logger, task, recipe_t.image, recipe.image)
    return recipe


def update_recipe(logger, task, recipe, recipe_t):
    """Updates an existing recipe and audits what changed. Returns True if anything did."""
    changes = {}

    def sync(field, **kwargs):
        field_changes = sync_related(**kwargs)
        if field_changes:
            changes[field] = field_changes

    with transaction.atomic():
        update_simple_fields(logger, task, recipe, staged_fields(recipe_t), Recipe, changes)

        sync(
            "preparation",
            existing_qs=recipe.preparation.all(),
            incoming_list=staged_preparation(recipe_t),
            key=lambda item: (item["section"], item["step"]) if isinstance(item, dict) else (item.section, item.step),
            fields=["description"],
            create_fn=lambda item: Preparation.objects.create(recipe=recipe, **item),
            delete_fn=lambda obj: obj.delete(),
        )
        sync(
            "ingredients",
            existing_qs=recipe.ingredients.select_related("ingredient"),
            incoming_list=staged_quantities(recipe_t),
            key=lambda item: item["name"] if isinstance(item, dict) else item.ingredient.name,
            fields=QUANTITY_FIELDS,
            create_fn=lambda item: _create_quantity(recipe, item),
            delete_fn=lambda obj: obj.delete(),
        )
        sync(
            "useful_tools",
            existing_qs=recipe.useful_tools.all(),
            incoming_list=[{"text": tool.text} for tool in recipe_t.useful_tools.all()],
            key="text",
            fields=[],
            create_fn=lambda item: recipe.useful_tools.add(UsefulTool.objects.get_or_create(text=item["text"])[0]),
            delete_fn=recipe.useful_tools.remove,
        )
        sync(
            "tags",
            existing_qs=recipe.tags.all(),
            incoming_list=[{"text": tag.text} for tag in recipe_t.tags.all()],
            key="text",
            fields=[],
            create_fn=lambda item: recipe.tags.add(Tag.objects.get_or_create(text=item["text"])[0]),
            delete_fn=recipe.tags.remove,
        )

        nutrition = staged_nutrition(recipe_t)
        if nutrition and recipe.nutrition_information:
            nutrition_changes = {}
            update_simple_fields(
                logger, task, recipe.nutrition_information, nutrition, NutritionInformation, nutrition_changes)
            if nutrition_changes:
                changes["nutrition_information"] = [c for field in nutrition_changes.values() for c in field]
        elif nutrition:
            recipe.nutrition_information = NutritionInformation.objects.create(**nutrition)
            recipe.save()
            changes["nutrition_information"] = [{"created": nutrition}]

        if changes:
            record_changes(RecipeAuditLog, recipe, task, changes, lambda: recipe_snapshot(recipe))

    if "image" in changes and recipe.image:
        upload_image(logger, task, recipe_t.image, recipe.image)
    return bool(changes)

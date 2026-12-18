"""Writes one transformed ingredient to the real ingredient tables."""

from django.db import transaction

from apps.etl_app.etl.common.images import storage_path, upload_image
from apps.etl_app.etl.load.functions import record_changes, write_audit_log
from apps.etl_app.functions import add_many_to_many, sync_related, update_simple_fields
from apps.ingredient_app.models import Image, Ingredient, IngredientAuditLog, Tag

SIMPLE_FIELDS = [
    "title", "brand", "description", "category",
    "old_size", "size", "size_type",
    "portions", "portion_size", "portion_unit", "portion_price",
    "bulk_price", "bulk_unit", "minimum_size_for_bulk",
    "about_the_product", "caracteristics", "other_information",
    "nutrition_information", "legal_info",
]


def ingredient_snapshot(ingredient):
    """The ingredient as stored in its Create and Delete audit logs."""
    data = {field: getattr(ingredient, field) for field in ["id", "company", "source_link", *SIMPLE_FIELDS]}
    data["tags"] = list(ingredient.tags.values_list("text", flat=True))
    data["images"] = list(ingredient.images.values_list("path", flat=True))
    return data


def staged_images(ingredient_t):
    """{bucket path: local path} of the staged images."""
    return {
        storage_path(ingredient_t.company, "ingredients", image.path): image.path
        for image in ingredient_t.images.all()
    }


def create_ingredient(logger, task, ingredient_t):
    """Creates the ingredient with its tags, images and Create audit log, in one transaction."""
    images = staged_images(ingredient_t)
    with transaction.atomic():
        ingredient = Ingredient.objects.create(
            company=ingredient_t.company,
            source_link=ingredient_t.source_link,
            **{field: getattr(ingredient_t, field) for field in SIMPLE_FIELDS},
        )
        add_many_to_many([{"text": tag.text} for tag in ingredient_t.tags.all()], Tag, "text", ingredient.tags)
        for path in images:
            Image.objects.update_or_create(path=path, defaults={"ingredient": ingredient})
        write_audit_log(IngredientAuditLog, ingredient, task, IngredientAuditLog.Type.Create,
                        snapshot=ingredient_snapshot(ingredient))
    for path, local_path in images.items():
        upload_image(logger, task, local_path, path)
    return ingredient


def update_ingredient(logger, task, ingredient, ingredient_t):
    """Updates an existing ingredient and audits what changed. Returns True if anything did."""
    images = staged_images(ingredient_t)
    changes = {}
    with transaction.atomic():
        update_simple_fields(
            logger, task, ingredient, {field: getattr(ingredient_t, field) for field in SIMPLE_FIELDS},
            Ingredient, changes)

        tag_changes = sync_related(
            existing_qs=ingredient.tags.all(),
            incoming_list=[{"text": tag.text} for tag in ingredient_t.tags.all()],
            key="text",
            fields=[],
            create_fn=lambda item: ingredient.tags.add(Tag.objects.get_or_create(text=item["text"])[0]),
            delete_fn=ingredient.tags.remove,
        )
        if tag_changes:
            changes["tags"] = tag_changes

        image_changes = sync_related(
            existing_qs=ingredient.images.all(),
            incoming_list=[{"path": path} for path in images],
            key="path",
            fields=[],
            create_fn=lambda item: Image.objects.update_or_create(
                path=item["path"], defaults={"ingredient": ingredient}),
            delete_fn=lambda image: image.delete(),
        )
        if image_changes:
            changes["images"] = image_changes

        if changes:
            record_changes(IngredientAuditLog, ingredient, task, changes, lambda: ingredient_snapshot(ingredient))

    for change in image_changes:
        if "created" in change:
            path = change["created"]["path"]
            upload_image(logger, task, images[path], path)
    return bool(changes)

import threading

from apps.common.constants import COMPANY_CONTINENTE
from apps.common.models import ProcessType
from apps.etl_app.constants import LoadType
from apps.etl_app.etl.load.functions import finish_or_pause, load_in_parallel, log_load_summary, write_audit_log
from apps.etl_app.etl.load.ingredient.functions import create_ingredient, ingredient_snapshot, update_ingredient
from apps.etl_app.functions import (
    check_if_task_stopped,
    check_task_stopping_condition,
    print_header,
    print_sub_header,
    start_sub_db,
)
from apps.etl_app.staging.models import TRANSFORMED_PRODUCT_MODELS, TransformedProduct
from apps.ingredient_app.models import Ingredient, IngredientAuditLog

MAX_THREADS = 2


def load_ingredient(logger, task, ingredient_t, stopping_offset):
    """
    Creates or updates the ingredient of one transformed row. An ingredient is
    identified by its company and product page.

    Returns:
        tuple: (processed: bool, stopping_condition_reached: bool, LoadType)
    """
    prefix = f"[Thread {threading.current_thread().name}] Loading Ingredient {ingredient_t.id}:"

    if check_if_task_stopped(task):
        logger.debug(f"{prefix} Stop signal detected, exiting before processing.")
        return False, True, LoadType.NONE
    if check_task_stopping_condition(task, stopping_offset):
        logger.info(f"{prefix} Stopping condition reached.")
        return False, True, LoadType.NONE
    if not ingredient_t.is_valid:
        logger.info(f"{prefix} Marked as invalid. Skipping load.")
        return False, False, LoadType.NONE

    ingredient = Ingredient.objects.filter(
        company=ingredient_t.company, source_link=ingredient_t.source_link).first()
    if ingredient is None:
        logger.info(f"{prefix} New ingredient, creating it.")
        create_ingredient(logger, task, ingredient_t)
        return True, False, LoadType.CREATED

    changed = update_ingredient(logger, task, ingredient, ingredient_t)
    logger.info(f"{prefix} {'Updated' if changed else 'No changes detected'}.")
    return True, False, LoadType.CHANGED if changed else LoadType.UNCHANGED


def audit_deleted_ingredients(logger, task):
    """Writes a Delete audit log for every ingredient of the company missing from the staged data."""
    print_sub_header(logger, "Auditing Deleted Ingredients")
    staged_links = set(TransformedProduct.objects.values_list("source_link", flat=True))
    existing = dict(Ingredient.objects.filter(company=task.company.name).values_list("id", "source_link"))
    deleted = Ingredient.objects.filter(id__in=[id for id, link in existing.items() if link not in staged_links])
    for ingredient in deleted:
        write_audit_log(IngredientAuditLog, ingredient, task, IngredientAuditLog.Type.Delete,
                        snapshot=ingredient_snapshot(ingredient))
    logger.info(f"  - Found {len(deleted)} deleted {task.process}.")
    logger.info("")
    return len(deleted)


def load_ingredients(logger, task, resume):
    print_header(logger, f"{'Resuming' if resume else 'Starting'} {task.type} for all {task.process} from {task.company.name}.")
    logger.info("")
    start_sub_db(logger=logger, task=task, models=TRANSFORMED_PRODUCT_MODELS)

    threads = task.properties.get("Threads", MAX_THREADS)
    logger.info(f"Task Properties: Threads: {threads}")

    task.items_expected = TransformedProduct.objects.filter(id__gt=task.step).count()
    task.save()

    completed, statistics = load_in_parallel(logger, task, threads, TransformedProduct, load_ingredient)
    if completed:
        statistics[LoadType.DELETED] = audit_deleted_ingredients(logger, task)

    log_load_summary(logger, task, TransformedProduct, "is_valid", statistics)
    return finish_or_pause(logger, task, completed)


def _load_ingredients(logger, task, resume):
    """Entry point: loads the ingredients of the task's company, if its process is implemented."""
    if ProcessType.INGREDIENTS.value not in task.company.processes:
        task.increment_errors(logger, "Company of task does not have an Ingredient's process.")
        return
    if task.company.name == COMPANY_CONTINENTE:
        return load_ingredients(logger, task, resume)
    task.increment_errors(logger, "Company of task does not have an Ingredient's process implemented.")

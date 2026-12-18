import threading

from apps.common.constants import COMPANY_CONTINENTE
from apps.common.models import ProcessType
from apps.etl_app.constants import LoadType
from apps.etl_app.etl.load.functions import finish_or_pause, load_in_parallel, log_load_summary, write_audit_log
from apps.etl_app.etl.load.recipe.functions import create_recipe, recipe_snapshot, update_recipe
from apps.etl_app.functions import (
    check_if_task_stopped,
    check_task_stopping_condition,
    print_header,
    print_sub_header,
    start_sub_db,
)
from apps.etl_app.staging.models import TRANSFORMED_RECIPE_MODELS, TransformedRecipe
from apps.recipe_app.models import Recipe, RecipeAuditLog

MAX_THREADS = 2


def load_recipe(logger, task, recipe_t, stopping_offset):
    """
    Creates or updates the recipe of one transformed row. A recipe is
    identified by its source page.

    Returns:
        tuple: (processed: bool, stopping_condition_reached: bool, LoadType)
    """
    prefix = f"[Thread {threading.current_thread().name}] Loading Recipe {recipe_t.id}:"

    if check_if_task_stopped(task):
        logger.debug(f"{prefix} Stop signal detected, exiting before processing.")
        return False, True, LoadType.NONE
    if check_task_stopping_condition(task, stopping_offset):
        logger.info(f"{prefix} Stopping condition reached.")
        return False, True, LoadType.NONE
    if not recipe_t.valid:
        logger.info(f"{prefix} Marked as invalid. Skipping load.")
        return False, False, LoadType.NONE

    recipe = Recipe.objects.filter(source_link=recipe_t.source_link).first()
    if recipe is None:
        logger.info(f"{prefix} New recipe, creating it.")
        create_recipe(logger, task, recipe_t)
        return True, False, LoadType.CREATED

    changed = update_recipe(logger, task, recipe, recipe_t)
    logger.info(f"{prefix} {'Updated' if changed else 'No changes detected'}.")
    return True, False, LoadType.CHANGED if changed else LoadType.UNCHANGED


def audit_deleted_recipes(logger, task):
    """Writes a Delete audit log for every recipe of the company missing from the staged data."""
    if task.company.user_account is None:
        return 0  # the company's recipes are the ones its account created
    print_sub_header(logger, "Auditing Deleted Recipes")
    staged_links = set(TransformedRecipe.objects.values_list("source_link", flat=True))
    existing = dict(Recipe.objects.filter(created_by=task.company.user_account).values_list("id", "source_link"))
    deleted = Recipe.objects.filter(id__in=[id for id, link in existing.items() if link not in staged_links])
    for recipe in deleted:
        write_audit_log(RecipeAuditLog, recipe, task, RecipeAuditLog.Type.Delete,
                        snapshot=recipe_snapshot(recipe))
    logger.info(f"  - Found {len(deleted)} deleted {task.process}.")
    logger.info("")
    return len(deleted)


def load_recipes(logger, task, resume):
    print_header(logger, f"{'Resuming' if resume else 'Starting'} {task.type} for all {task.process} from {task.company.name}.")
    logger.info("")
    start_sub_db(logger=logger, task=task, models=TRANSFORMED_RECIPE_MODELS)

    threads = task.properties.get("Threads", MAX_THREADS)
    logger.info(f"Task Properties: Threads: {threads}")

    task.items_expected = TransformedRecipe.objects.filter(id__gt=task.step).count()
    task.save()

    completed, statistics = load_in_parallel(logger, task, threads, TransformedRecipe, load_recipe)
    if completed:
        statistics[LoadType.DELETED] = audit_deleted_recipes(logger, task)

    log_load_summary(logger, task, TransformedRecipe, "valid", statistics)
    return finish_or_pause(logger, task, completed)


def _load_recipes(logger, task, resume):
    """Entry point: loads the recipes of the task's company, if its process is implemented."""
    if ProcessType.RECIPES.value not in task.company.processes:
        task.increment_errors(logger, "Company of task does not have a Recipe's process.")
        return
    if task.company.name == COMPANY_CONTINENTE:
        return load_recipes(logger, task, resume)
    task.increment_errors(logger, "Company of task does not have a Recipe's process implemented.")

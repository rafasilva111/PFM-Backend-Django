"""Parts of the load step shared by recipes and ingredients."""

import concurrent.futures
import json
import traceback

from apps.etl_app.etl.common.threads import DatabaseThreadPoolExecutor
from apps.etl_app.constants import LoadType
from apps.etl_app.functions import check_if_task_stopped, flatten_changes, print_sub_header


def _as_text(value):
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _target_name(model):
    """Name of the audited object's foreign key: "recipe" or "ingredient"."""
    return model._meta.model_name.removesuffix("auditlog")


def write_audit_log(model, target, task, type, snapshot=None, field=None, changes=None):
    """
    Records a change to ``target`` in ``model`` (RecipeAuditLog or IngredientAuditLog).

    There is one open entry per target and type (and field, for updates): loading again
    before staff accept it refreshes that entry instead of adding another.

    Args:
        snapshot: The serialized target, for Create and Delete.
        field, changes: The field and its changes (see sync_related), for Update.
    """
    name = _target_name(model)
    values = {"task": task}
    lookup = {name: target, "type": type, "accepted": False}

    if type == model.Type.Update:
        if not field or not changes:
            raise ValueError("field and changes are required for an Update audit log.")
        old, new, kind = flatten_changes(changes)
        lookup["field"] = field
        values.update(old_value=_as_text(old), new_value=_as_text(new), sub_type=kind,
                      description=f"Updated {field} {name.capitalize()} {target.id}")
    else:
        key = "new_value" if type == model.Type.Create else "old_value"
        values.update({"field": "class", key: _as_text(snapshot),
                       "description": f"{type} {name.capitalize()} {target.id}"})

    audit_log = model.objects.filter(**lookup).first()
    if audit_log is None:
        return model.objects.create(**lookup, **{k: v for k, v in values.items() if k not in lookup})
    for key, value in values.items():
        setattr(audit_log, key, value)
    audit_log.save()
    return audit_log


def record_changes(model, target, task, changes, snapshot):
    """
    Audits the changes of an existing object. If staff have not accepted its Create entry
    yet, that entry is refreshed: they will review the object as a whole.
    """
    open_create = {_target_name(model): target, "type": model.Type.Create, "accepted": False}
    if model.objects.filter(**open_create).exists():
        write_audit_log(model, target, task, model.Type.Create, snapshot=snapshot())
        return
    for field, field_changes in changes.items():
        write_audit_log(model, target, task, model.Type.Update, field=field, changes=field_changes)
    target.verified = False
    target.save()


def load_in_parallel(logger, task, threads, staging_model, load_fn):
    """
    Runs ``load_fn(logger, task, instance, offset)`` over the staged rows past the task's step.

    Returns:
        tuple: (completed, statistics), statistics being a count per LoadType.
    """
    from apps.etl_app.models import ThresholdCondition

    statistics = dict.fromkeys(LoadType, 0)
    condition = task.owner_job.stopping_condition if task.owner_job else None
    offset = task.step + condition.threshold_value if isinstance(condition, ThresholdCondition) else None

    instances = staging_model.objects.filter(id__gt=task.step).order_by("id")
    total = instances.count()
    if total == 0:
        logger.info(f"No {task.process} found to {task.type}.")
        return True, statistics
    logger.info(f"Found {total} {task.process} to {task.type}.")
    logger.info("")

    stopped = False
    with DatabaseThreadPoolExecutor(max_workers=threads) as executor:
        futures = []
        for instance in instances:
            if check_if_task_stopped(task):
                logger.info("Stop signal detected — no new loading tasks will be submitted.")
                break
            futures.append(executor.submit(load_fn, logger, task, instance, offset))

        try:
            for future in concurrent.futures.as_completed(futures):
                if check_if_task_stopped(task):
                    logger.info("Stop signal detected — waiting for running loading threads to finish...")
                    break
                try:
                    result, condition_reached, load_type = future.result()
                except Exception as e:
                    task.increment_errors(logger, f"Failed to load {task.process}: {e}", traceback.format_exc())
                    continue

                stopped = stopped or condition_reached
                if result:
                    task.step += 1
                    task.items_processed += 1
                    task.save()
                statistics[load_type] += 1
        finally:
            executor.shutdown(wait=True, cancel_futures=True)

    return not (stopped or check_if_task_stopped(task)), statistics


def log_load_summary(logger, task, staging_model, valid_field, statistics):
    valid = staging_model.objects.filter(**{valid_field: True}).count()
    invalid = staging_model.objects.filter(**{valid_field: False}).count()
    print_sub_header(logger, "Loading Summary")
    for label, value in (
        ("Expected", task.items_expected), ("Processed", task.items_processed),
        ("Errors", task.errors), ("Warnings", task.warnings),
        ("Valid", valid), ("Invalid", invalid),
        ("Created", statistics[LoadType.CREATED]), ("Changed", statistics[LoadType.CHANGED]),
        ("Unchanged", statistics[LoadType.UNCHANGED]), ("Deleted", statistics[LoadType.DELETED]),
    ):
        logger.info(f"  - {label}: {value}")
    logger.info("")


def finish_or_pause(logger, task, completed):
    if completed:
        task.finish()
        logger.info("✅ Task successfully completed.")
    else:
        task.pause()
        logger.info("⚠️ Task paused before full completion.")
    logger.info("")
    return task

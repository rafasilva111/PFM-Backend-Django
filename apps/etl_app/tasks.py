###
# General Imports
##

## Django Utilities
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

## Celery App
from config.celery import app

## Standard Libraries
import os
import signal
import time
import logging

### App-specific imports

## Functions
from apps.etl_app.functions import configure_task_logging, configure_job_logging
from apps.common.models import ProcessType
from apps.etl_app.etl.extract.recipe.main import _extract_recipes
from apps.etl_app.etl.transform.recipe.main import _transform_recipes
from apps.etl_app.etl.load.recipe.main import _load_recipes

from apps.etl_app.etl.extract.ingredient.main import _extract_ingredients
from apps.etl_app.etl.transform.ingredient.main import _transform_ingredients
from apps.etl_app.etl.load.ingredient.main import _load_ingredients

# Set up main logger
main_logger = logging.getLogger('django')


###
# Job Task Functions
##

@app.task
def _launch_job(job_id, force_start=False):
    """
    Initializes a job, creating or resuming associated tasks as needed.

    - If a job has no associated tasks, it will create a new one.
    - If the last task is paused, it resumes that task.
    - If the last task is finished, it creates a new task.
    
    Args:
        job_id (int): ID of the Job to initialize.
    """
    from apps.etl_app.models import Job, JobTriggerHistory
    
    # Assert the job trigger
    if force_start:
        job_trigger_type = JobTriggerHistory.Type.FORCE_START
    else:
        job_trigger_type = JobTriggerHistory.Type.STARTING_CONDITION
    
    # Lock the job row for the whole decision so a beat trigger and a force start
    # that overlap can't both create a task.
    with transaction.atomic():
        try:
            job = Job.objects.select_for_update().get(id=job_id)
        except Job.DoesNotExist:
            main_logger.error(f'Job {job_id} does not exist')
            return

        if not job.enabled and not force_start:
            return

        return _launch_job_locked(job, job_trigger_type, force_start)


def _launch_job_locked(job, job_trigger_type, force_start):
    from apps.etl_app.models import Task, JobTriggerHistory, TaskStatusConditionAwaiter
    job_id = job.id

    # Configure job-specific logging
    job_logger, job.log_path = configure_job_logging(job)
    job.save(update_fields=["log_path"])

    # Determine the status of the last task
    job_logger.info('')
    job_logger.info('')
    job_logger.info('Job Starting Condition triggered.')
    job_logger.info('')

    current_task = job.current_task
    job_logger.info('Checking for existing tasks...')
    
    " Check if job has starting condition "
    if current_task is None:
        job_logger.info('No existing task. Creating new task.')
        job_trigger_action = JobTriggerHistory.Action.CREATE_TASK
        
    elif current_task.status in [Task.Status.FINISHED, Task.Status.CANCELED]:
        job_logger.info(f'Task {current_task.id} has Finished. Creating new task...')
        job_trigger_action = JobTriggerHistory.Action.CREATE_TASK
        
    elif current_task.status == Task.Status.PAUSED:
        job_logger.info(f'Task {current_task.id} is Paused. Resuming task...')
        job_trigger_action = JobTriggerHistory.Action.RESUME_TASK
        
    elif current_task.status == Task.Status.FAILED and force_start:
        job_logger.info(f'Task {current_task.id} has Failed. Creating new task...')
        job_trigger_action = JobTriggerHistory.Action.CREATE_TASK
    
    else: # If the task is running or starting, we don't want to start a new job
        job_logger.info(f'Job {job_id} was not started due to Task {current_task.id} with status {current_task.status}.')
        return

    " Persist a Job Trigger History "
    job.create_job_trigger_history(
        type = job_trigger_type,
        action = job_trigger_action
    )
    
    
    
    
    if job_trigger_action == JobTriggerHistory.Action.CREATE_TASK:
        
        " Create a new task if the last task was finished or if there was no task "
        current_task = Task.objects.create(
            type=job.type,
            owner_job=job,
            parent_task=job.parent_task,
            parent_job=job.parent_job,
            company=job.company,
            process=job.process,
            properties=job.properties
        )
        
        " Assert if parent task is running and if it is add job to the awaiting queue "
        if (job.parent_task and job.parent_task.status == Task.Status.RUNNING) or (job.parent_job and job.parent_job.is_current_task_running()):
            
            
            if job.parent_job:
                task_condition_waiter, created = TaskStatusConditionAwaiter.objects.get_or_create(
                    dependent_task=current_task,
                    owner_task=job.parent_job.current_task,
                )
                
                
                job_logger.warning(f'Task {current_task.id} was created but not launched due to Parent Job {job.parent_job.id} with status {job.parent_job.current_task.status}.')
            else:
                task_condition_waiter, created = TaskStatusConditionAwaiter.objects.get_or_create(
                    dependent_task=current_task,
                    owner_task=job.parent_task,
                )
                
                job_logger.warning(f'Task {current_task.id} was not resumed due to Parent Task {job.parent_task.id} with status {job.parent_task.status}.')
                
            if created:
                job_logger.info('Added to the awaiting queue.')
            else:
                job_logger.warning('Already in the awaiting queue. Skipping task launch.')
        else:
            " Launch the task "
            current_task.launch()
            
            job_logger.info('')
            job_logger.info(f'Task {current_task.id} created.')
        
    elif job_trigger_action == JobTriggerHistory.Action.RESUME_TASK:
        
        " Assert if parent task is running and if it is add job to the awaiting queue "
        if (job.parent_task and job.parent_task.status == Task.Status.RUNNING) or (job.parent_job and job.parent_job.is_current_task_running()):
            
            if job.parent_job:
                task_condition_waiter, created = TaskStatusConditionAwaiter.objects.get_or_create(
                    dependent_task=current_task,
                    owner_task=job.parent_job.current_task,
                )
                
                
                job_logger.warning(f'Task {current_task.id} was created but not launched due to Parent Job {job.parent_job.id} with status {job.parent_job.current_task.status}.')
            else:
                task_condition_waiter, created = TaskStatusConditionAwaiter.objects.get_or_create(
                    dependent_task=current_task,
                    owner_task=job.parent_task,
                )
                
                job_logger.warning(f'Task {current_task.id} was not resumed due to Parent Task {job.parent_task.id} with status {job.parent_task.status}.')
                
            if created:
                job_logger.info('Added to the awaiting queue.')
            else:
                job_logger.warning('Already in the awaiting queue. Skipping task launch.')
        else:
            
            " Resume the task "
            current_task.resume()
            
            job_logger.info('')
            job_logger.info(f'Task {current_task.id} resumed.')
          
@app.task
def _stop_job(job_id):
    
    from apps.etl_app.models import Job

    try:
        job = Job.objects.get(id=job_id)
    except Job.DoesNotExist:
        main_logger.error(f'Job {job_id} does not exist')
        return

    # Configure job-specific logging
    job_logger, job.log_path = configure_job_logging(job)
    job.save(update_fields=["log_path"])

    # Get the current task
    current_task = job.tasks.order_by('-created_at').first()
    if current_task is None:
        job_logger.info('Job Stopping Condition triggered, but the job has no task to pause.')
        return
    
    # Determine the status of the last task
    job_logger.info('')
    job_logger.info('')
    job_logger.info('Job Stopping Condition triggered.')
    job_logger.info('')
    

    job_logger.info(f'Pausing current active Task ( {current_task.id} ).')
    current_task.pause()
    job_logger.info('')
    job_logger.info(f'Task {current_task.id} Paused.')


    

###
# Task Functions
##

@app.task
def _launch_task(task_id, resume=True):
    """
    Launches a specific task, running a test task based on the task type.

    - Configures logging and updates task status to RUNNING.
    - Initiates a test task with varying counts based on task type.

    Args:
        task_id (int): ID of the Task to launch.
    """
    from apps.etl_app.models import Task
    
    from apps.etl_app import drivers

    task = Task.objects.filter(id=task_id).first()
    if task is None:
        main_logger.warning(f'Task {task_id} was deleted while queued; skipping.')
        return None

    # Only start a task that is still WAITING: if it was cancelled or paused while
    # queued, the web process's decision wins.
    if not task._set_state(only_if_status=[Task.Status.WAITING], status=Task.Status.RUNNING):
        main_logger.info(f'Task {task_id} is {task.status}, not WAITING; skipping launch.')
        return None

    logger, task.log_path = configure_task_logging(task)
    task.save(update_fields=['log_path'])

    try:
        return _run_task(logger, task, resume)
    finally:
        # Quit every browser this task started, whatever happened.
        drivers.quit_all()


def _run_task(logger, task, resume):
    from apps.etl_app.models import Task

    match task.type:
        case Task.TaskType.TEST:
            max_count = 10
            return test_task(logger, task, max_count, resume)
            
        case Task.TaskType.EMPTY:
            max_count = 1
            return test_task(logger, task, max_count, resume)
            
        case Task.TaskType.FAILURE:
            max_count = -1
            return test_task(logger, task, max_count, resume)
        
        case Task.TaskType.MID_FAILURE:
            max_count = -10
            return test_task(logger, task, max_count, resume)
            
                
        case Task.TaskType.EXTRACT:

            match task.process:
                case ProcessType.INGREDIENTS:
                    return _extract_ingredients(logger, task, resume)
                case ProcessType.RECIPES:
                    return _extract_recipes(logger, task, resume)
                
        case  Task.TaskType.TRANSFORM:
            match task.process:
                case ProcessType.INGREDIENTS:
                    return _transform_ingredients(logger, task, resume)
                case ProcessType.RECIPES:
                    return _transform_recipes(logger, task, resume)
    
        case Task.TaskType.LOAD:
    
            match task.process:
                case ProcessType.INGREDIENTS:
                    return _load_ingredients(logger, task, resume)
                case ProcessType.RECIPES:
                    return _load_recipes(logger, task, resume)
                
        case Task.TaskType.FULL_PROCESS:
                    
            match task.process:
                case ProcessType.INGREDIENTS:
                    logger.info('Yet to be done')
                    pass
                case ProcessType.RECIPES:
                    #__extract_recipes(logger,task)
                    #__transform_recipes(logger,task)
                    #__load_recipes(logger,task)
                    logger.info('Yet to be done')
                    
                    pass
                                



###
# Helper Functions
##

def test_task(logger, task, max_count=10000, continue_mode=True):
    """
    A helper function to simulate task processing by counting to a max value.

    - Logs each count increment and the task start/completion.
    - If max_count == -1, raises an exception to simulate a failure.

    Args:
        logger (logging.Logger): The logger to use for logging task events.
        task (Task): The task instance associated with the counting.
        max_count (int): The maximum count for the test task. Defaults to 10000.
    
    Raises:
        Exception: If max_count is less than 0.
    """
    logger.info("")
    logger.info("Executing Task...")
    logger.info("")
    
    trigger_failure = False
    
    if max_count == -1:
        trigger_failure = True

    elif max_count < -1:
        max_count = - max_count
        trigger_failure = True
        

    counter = task.step if continue_mode else 0
    

    while counter < max_count:
        counter += 1
        
        logger.info(f"Counting at: {counter} .")
        
        time.sleep(1)
        # Save state to avoid losing the counter value in case of failure or pause
        task.items_processed = counter
        task.step = counter
        task.save(update_fields=['items_processed', 'step'])
    
    # Check if a failure was triggered
    if trigger_failure:
        logger.info("Failure was triggered.")
        raise Exception("Failure was triggered.")
    
    logger.info("")
    logger.info("> Done...")
    logger.info("")
    
    # Update task status to finished
    task.finish()
    
    return task

REAPER_SUSPECTS_CACHE_KEY = "etl:reaper:suspects"
REAPER_GRACE_PERIOD = timedelta(minutes=15)


@app.task
def _reap_zombie_tasks():
    """
    Cancel RUNNING tasks whose Celery task is no longer active on any worker.

    Safe against slow / busy workers:
      - when ``inspect().active()`` gives no answer the run is skipped;
      - a task must be missing from two consecutive inspections to be reaped;
      - tasks started less than REAPER_GRACE_PERIOD ago are never reaped.
    """
    from apps.etl_app.models import Task

    active = app.control.inspect(timeout=5).active()
    if not active:
        main_logger.warning("Zombie reaper: no answer from the workers, skipping this run.")
        return 0

    active_celery_ids = {task['id'] for tasks in active.values() for task in tasks}

    cutoff = timezone.now() - REAPER_GRACE_PERIOD
    candidates = Task.objects.filter(status=Task.Status.RUNNING, started_at__lt=cutoff)
    missing = {task.id for task in candidates if task.celery_task_id not in active_celery_ids}

    previous_suspects = set(cache.get(REAPER_SUSPECTS_CACHE_KEY) or [])
    to_reap = missing & previous_suspects
    cache.set(REAPER_SUSPECTS_CACHE_KEY, list(missing - to_reap), timeout=None)

    for task in Task.objects.filter(id__in=to_reap):
        task.cancel()

    if to_reap:
        main_logger.info(f"Zombie reaper: cancelled {len(to_reap)} task(s): {sorted(to_reap)}")
    return len(to_reap)


import subprocess


@app.task
def kill_orphaned_firefox():
    """
    Kill headless Firefox / geckodriver processes that were orphaned (re-parented
    to PID 1 after their task's process died). Browsers that still belong to a
    running task are never touched.
    """
    killed_pids = []
    try:
        result = subprocess.run(["ps", "-eo", "pid=,ppid=,args="], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return killed_pids

    for line in result.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        pid, ppid, args = parts
        if ppid != "1" or not ("geckodriver" in args or ("firefox" in args and "--headless" in args)):
            continue
        try:
            os.kill(int(pid), signal.SIGKILL)
            killed_pids.append(int(pid))
        except (ProcessLookupError, PermissionError, ValueError):
            continue

    return killed_pids

# === STANDARD LIBRARY IMPORTS ==================================================
import os
import shutil
import logging
import unicodedata
import re
import html
from collections import deque

# === THIRD-PARTY IMPORTS =======================================================
from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.common.exceptions import WebDriverException

# === DJANGO IMPORTS ============================================================
from django.utils import timezone
from django.conf import settings

# === LOCAL IMPORTS =============================================================
from apps.etl_app.constants import JOBS_LOG_DIR, TASKS_LOG_DIR
from apps.etl_app.staging.db import StagingError, open_staging_db

# === CONSTANTS =================================================================
PAGE_LOAD_TIMEOUT = 60  # seconds

# === FUNCTIONS =================================================================

def configure_logging(log_folder):
    """
    Configures structured logging for a given log folder, creating separate log files for INFO and ERROR levels.

    Workflow:
        1. Format log filenames with the current date.
        2. Ensure the log folder exists.
        3. Build full paths for info and error log files.
        4. Get or create the logger instance.
        5. Clear existing handlers to avoid duplication.
        6. Create and configure handlers for INFO and ERROR levels.
        7. Set logging format and level.
        8. Attach handlers to the logger.
        9. Return the logger and info log filename.

    Args:
        log_folder (str): Relative path to the log folder.

    Returns:
        tuple: (logger, info_log_filename) - Configured logger and path to the info log file.

    Notes:
        - Uses Django settings.BASE_DIR for absolute paths.
        - Ensures logs are separated by level and date.
        - Handlers are cleared before adding new ones to prevent duplicate logs.
    """
    # === STEP 1: FORMAT LOG FILENAMES ==========================================
    date = timezone.now().strftime("%d_%m_%Y")
    info_log_filename = f'{log_folder}/info__{date}.log'

    # === STEP 2: ENSURE LOG FOLDER EXISTS ======================================
    log_folder_path = f"{settings.BASE_DIR}/{log_folder}"
    os.makedirs(log_folder_path, exist_ok=True)

    # === STEP 3: BUILD FULL LOG FILE PATHS =====================================
    _info_log_filename = f"{log_folder_path}/info__{date}.log"
    _error_log_filename = f"{log_folder_path}/errors__{date}.log"

    # === STEP 4: GET LOGGER INSTANCE ===========================================
    logger = logging.getLogger(__name__)

    # === STEP 5: CLEAR EXISTING HANDLERS =======================================
    if logger.hasHandlers():
        logger.handlers.clear()

    # === STEP 6: CREATE AND CONFIGURE HANDLERS =================================
    info_handler = logging.FileHandler(_info_log_filename)
    info_handler.setLevel(logging.INFO)

    error_handler = logging.FileHandler(_error_log_filename)
    error_handler.setLevel(logging.ERROR)

    # === STEP 7: SET LOGGING FORMAT AND LEVEL ==================================
    formatter = logging.Formatter(
        '[%(asctime)s] [%(levelname)s] %(message)s', datefmt='%d/%m/%Y %H:%M:%S')
    info_handler.setFormatter(formatter)
    error_handler.setFormatter(formatter)

    logger.setLevel(logging.DEBUG)

    # === STEP 8: ATTACH HANDLERS TO LOGGER =====================================
    logger.addHandler(info_handler)
    logger.addHandler(error_handler)

    # === STEP 9: RETURN LOGGER AND INFO LOG PATH ===============================
    return logger, info_log_filename


def configure_job_logging(job):
    """
    Configures logging for a specific job, creating a dedicated log folder and logger.

    Workflow:
        1. Build the log folder path using the job ID.
        2. Call configure_logging to set up the logger and log files.
        3. Return the logger and info log path.

    Args:
        job (Job): Job instance for which logging is configured.

    Returns:
        tuple: (logger, info_log_path) - Configured logger and info log file path.
    """
    # === STEP 1: BUILD LOG FOLDER PATH =========================================
    log_folder = f"{JOBS_LOG_DIR}/{job.id}"

    # === STEP 2: CONFIGURE LOGGING =============================================
    logger, info_log_path = configure_logging(log_folder)

    # === STEP 3: RETURN LOGGER AND INFO LOG PATH ===============================
    return logger, info_log_path


def configure_task_logging(task):
    """
    Configures logging for a specific task, creating a dedicated log folder and logger.

    Workflow:
        1. Build the log folder path using the task ID.
        2. Call configure_logging to set up the logger and log files.
        3. Return the logger and info log path.

    Args:
        task (Task): Task instance for which logging is configured.

    Returns:
        tuple: (logger, info_log_path) - Configured logger and info log file path.
    """
    # === STEP 1: BUILD LOG FOLDER PATH =========================================
    log_folder = f"{TASKS_LOG_DIR}/{task.id}"

    # === STEP 2: CONFIGURE LOGGING =============================================
    logger, info_log_path = configure_logging(log_folder)

    # === STEP 3: RETURN LOGGER AND INFO LOG PATH ===============================
    return logger, info_log_path


def start_db(task, models, path, reset=False, logger=None):
    """
    Opens the task's own staging file, where this step writes its results.

    Args:
        task (Task): The task; its ``sql_path`` is set to the file.
        models (list): Staging models to create tables for (all of one alias).
        path (str): Folder of the file.
        reset (bool): Start from an empty file instead of resuming.
        logger (logging.Logger, optional): Logger for structured logging.

    Returns:
        Task: The updated task.
    """
    if logger:
        logger.info(f"Initializing {task.type} database...")
        if reset:
            logger.info("Resetting Database...")

    os.makedirs(path, exist_ok=True)
    task.sql_path = f"{path}/db_{task.id}.sql"
    task.save()
    open_staging_db(models[0].staging_db, task.sql_path, models, reset=reset)

    if logger:
        logger.info("")
    return task


def get_source_sql_path(task):
    """
    Path of the staging file this task reads: the one its parent wrote (parent task,
    the owner job's parent job or parent task, or the parent job's current task).

    Raises:
        StagingError: If there is no parent, or it has not produced a file yet.
    """
    job = task.owner_job
    if task.parent_task:
        source = task.parent_task
    elif job and job.parent_job:
        source = job.parent_job.current_task
    elif job and job.parent_task:
        source = job.parent_task
    elif task.parent_job:
        source = task.parent_job.current_task
    else:
        raise StagingError("Task does not have a parent job or parent task to read from.")

    if not source or not source.sql_path:
        raise StagingError("The parent task has no SQL file. Most likely it has not been run yet.")
    if not os.path.exists(source.sql_path):
        raise StagingError(f"The parent task's SQL file does not exist: {source.sql_path}")
    return source.sql_path


def start_sub_db(logger, task, models):
    """
    Opens the staging file written by the parent task, to read its results.

    Args:
        logger (logging.Logger): Logger for structured logging.
        task (Task): The task whose parent wrote the file.
        models (list): Staging models in the file (all of one alias).
    """
    logger.info(f"Initializing {task.type} sub-database...")
    open_staging_db(models[0].staging_db, get_source_sql_path(task), models)
    logger.info("")


def create_driver(debug_mode=False):
    """
    Initializes and configures a Selenium Firefox WebDriver for automated browser tasks.

    Workflow:
        1. Determine geckodriver path based on debug mode.
        2. Check for existence of geckodriver and Firefox binary.
        3. Configure Firefox options for headless operation and resource limits.
        4. Set browser preferences for performance and security.
        5. Start the Firefox WebDriver service.
        6. Set page load timeout.
        7. Return the configured driver instance.

    Args:
        debug_mode (bool): If True, use local geckodriver and Firefox for debugging.

    Returns:
        webdriver.Firefox: Configured Firefox WebDriver instance.

    Raises:
        FileNotFoundError: If geckodriver or Firefox binary is missing.
        RuntimeError: If the driver fails to start.

    Notes:
        - Requires geckodriver and Firefox-ESR installed at specified locations.
        - Headless mode is enabled for non-GUI operation.
        - Browser preferences are set for reduced resource usage.
    """
    # === STEP 1: DETERMINE DRIVER PATH =========================================
    # Installed in the worker image (DockerFiles/Dockerfile, target "worker").
    driver_path = os.environ.get("GECKODRIVER_PATH") or shutil.which("geckodriver")

    # === STEP 2: CHECK DRIVER & FIREFOX EXISTENCE ==============================
    if not driver_path or not os.path.exists(driver_path):
        raise FileNotFoundError(f"Geckodriver not found at path: {driver_path}")

    if not os.path.exists("/usr/bin/firefox-esr"):
        raise FileNotFoundError("Firefox not found at /usr/bin/firefox-esr.")

    # === STEP 3: CONFIGURE FIREFOX OPTIONS =====================================
    options = webdriver.FirefoxOptions()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.binary_location = "/usr/bin/firefox-esr"

    # === STEP 4: SET BROWSER PREFERENCES =======================================
    options.set_preference("dom.ipc.processCount", 1)
    options.set_preference("browser.tabs.remote.autostart", True)
    options.set_preference("browser.tabs.remote.autostart.2", False)
    options.set_preference("permissions.default.stylesheet", 2)
    options.set_preference("dom.ipc.plugins.enabled.libflashplayer.so", False)

    # === STEP 5: START DRIVER SERVICE ===========================================
    service = Service(driver_path)
    try:
        driver = webdriver.Firefox(service=service, options=options)
    except WebDriverException as e:
        raise RuntimeError(f"Failed to start Firefox driver: {e}")

    # === STEP 6: SET PAGE LOAD TIMEOUT ==========================================
    driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)

    # === STEP 7: REGISTER & RETURN DRIVER =======================================
    # Registered per process so this task's browsers (and only these) are quit
    # when the task ends or is revoked.
    from apps.etl_app.drivers import register
    return register(driver)

def normalize_text(text):
    """
    Normalizes a string by removing accents, replacing spaces, and cleaning non-alphanumeric characters.

    Workflow:
        1. Normalize Unicode to decompose accents/diacritics.
        2. Remove accent marks.
        3. Replace spaces with underscores.
        4. Remove non-alphanumeric and non-underscore characters.
        5. Convert to lowercase and strip whitespace.

    Args:
        text (str): Input string to normalize.

    Returns:
        str: Normalized string suitable for filenames or identifiers.

    Notes:
        - Useful for generating safe, consistent keys or filenames.
    """
    # === STEP 1: UNICODE NORMALIZATION ==========================================
    normalized = unicodedata.normalize('NFD', text)
    # === STEP 2: REMOVE ACCENTS =================================================
    without_accents = ''.join(
        c for c in normalized if unicodedata.category(c) != 'Mn'
    )
    # === STEP 3: REPLACE SPACES =================================================
    with_underscores = without_accents.replace(' ', '_')
    # === STEP 4: REMOVE NON-ALPHANUMERIC ========================================
    clean_text = re.sub(r'[^\w]', '', with_underscores)
    # === STEP 5: FINAL CLEANUP ==================================================
    return clean_text.strip().lower()

def strip_markdown_json(text):
    """
    Extracts JSON content from a markdown code block.

    Workflow:
        1. Strip leading/trailing whitespace.
        2. Search for a markdown JSON code block using regex.
        3. If found, extract the JSON content.
        4. Return the extracted or original text.

    Args:
        text (str): Input string containing markdown-formatted JSON.

    Returns:
        str: Extracted JSON string or original text if no block found.

    Notes:
        - Useful for parsing JSON responses embedded in markdown.
    """
    # === STEP 1: STRIP WHITESPACE ==============================================
    text = text.strip()
    # === STEP 2: REGEX SEARCH FOR JSON BLOCK ====================================
    m = re.search(r"```json\s*(.*?)```", text, re.DOTALL)
    # === STEP 3: EXTRACT CONTENT IF FOUND =======================================
    if m:
        text = m.group(1)
    # === STEP 4: RETURN RESULT ==================================================
    return text

def tail_colored_log(filepath, offset=0, limit=50):
    """
    Efficiently reads and colorizes the last lines of a log file for HTML display.

    Workflow:
        1. Define color mapping for log levels.
        2. Compile regex patterns for log level highlighting.
        3. Read the last `limit + offset` lines using a deque.
        4. Extract the target lines, skipping `offset` from the end.
        5. Apply color coding to log levels.
        6. Wrap each line in HTML for display.
        7. Return the combined HTML string.

    Args:
        filepath (str): Path to the log file.
        offset (int): Number of lines from the end to skip.
        limit (int): Number of lines to read after offset.

    Returns:
        str: HTML string with colored log lines.

    Notes:
        - Gracefully handles missing files.
        - Designed for efficient reading of large log files.
    """
    # === STEP 1: COLOR MAPPING & PATTERNS =======================================
    COLOR_MAP = {
        "INFO": "#4A90E2",
        "WARNING": "#F5A623",
        "ERROR": "#D0021B"
    }
    PATTERNS = [
        (
            re.compile(fr"(\[{level}\])"),
            rf'<span style="color:{color};font-weight:bold;">\1</span>'
        )
        for level, color in COLOR_MAP.items()
    ]

    # === STEP 2: READ LAST LINES WITH DEQUE =====================================
    target_lines = offset + limit
    dq = deque(maxlen=target_lines)
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                dq.append(line.rstrip("\n"))
    except FileNotFoundError:
        return ""  # Gracefully handle missing file

    # === STEP 3: EXTRACT TARGET LINES ===========================================
    if offset > 0:
        lines = list(dq)[-(limit + offset):-offset]
    else:
        lines = list(dq)[-limit:]

    # === STEP 4: COLORIZE & WRAP IN HTML ========================================
    html_lines = []
    for line in lines:
        # Escape first: log lines contain scraped third-party text. Only the
        # spans added below are HTML.
        current_line = html.escape(line.lstrip())
        for pattern, replacement in PATTERNS:
            current_line = pattern.sub(replacement, current_line)
        html_lines.append(f'<div style="white-space: nowrap;">{current_line}</div>')

    # === STEP 5: RETURN HTML ====================================================
    return "".join(html_lines)

def count_lines(filepath):
    """
    Efficiently counts the number of lines in a large file.

    Workflow:
        1. Open the file in binary mode.
        2. Read the file in large blocks.
        3. Count newline characters in each block.
        4. Return the total line count.

    Args:
        filepath (str): Path to the file.

    Returns:
        int: Number of lines in the file.

    Notes:
        - Optimized for large files by reading in blocks.
    """
    # === STEP 1: INITIALIZE COUNTER =============================================
    count = 0
    # === STEP 2: READ BLOCKS & COUNT NEWLINES ===================================
    with open(filepath, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            count += block.count(b"\n")
    # === STEP 3: RETURN COUNT ===================================================
    return count

def check_if_task_stopped(task):
    """
    Checks if a task has been signaled to stop, cancel, or pause.

    Workflow:
        1. Refresh task state from the database.
        2. Check if task status is in stopped/canceled/paused states.
        3. Return True if stopped, otherwise False.

    Args:
        task (Task): Task instance to check.

    Returns:
        bool: True if task is stopped, canceled, or paused.

    Notes:
        - Uses Task.Status enums for comparison.
    """
    # === STEP 1: REFRESH TASK STATE =============================================
    from apps.etl_app.models import Task
    task.refresh_from_db()
    # === STEP 2: CHECK STATUS ===================================================
    return task.status in [Task.Status.CANCELED, Task.Status.STOPPED, Task.Status.PAUSED]

def check_task_stopping_condition(task, stopping_offset):
    # Check if the stopping condition offset is reached
    from apps.etl_app.models import JobTriggerHistory
    task.refresh_from_db()
    if stopping_offset and task.step > stopping_offset:
        task.owner_job.create_job_trigger_history(
            type=JobTriggerHistory.Type.STOPPING_CONDITION,
            action=JobTriggerHistory.Action.REST,
        )
        return True
    return False
    
def print_header(logger, text):
    """
    Logs a formatted header for major process steps.

    Workflow:
        1. Create a separator line based on text length.
        2. Log the separator, header text, and separator.

    Args:
        logger (logging.Logger): Logger instance.
        text (str): Header text to display.

    Returns:
        None

    Notes:
        - Used for visually separating major log sections.
    """
    # === STEP 1: FORMAT & LOG HEADER ============================================
    separator = "=" * (len(text) + 4)
    logger.info(separator)
    logger.info(f"\t| {text} |")
    logger.info(separator)

def print_sub_header(logger, text):
    """
    Logs a formatted subheader for intermediate process steps.

    Workflow:
        1. Format subheader text.
        2. Log the subheader and a blank line.

    Args:
        logger (logging.Logger): Logger instance.
        text (str): Subheader text to display.

    Returns:
        None

    Notes:
        - Used for visually separating intermediate log sections.
    """
    # === STEP 1: FORMAT & LOG SUBHEADER =========================================
    logger.info(f"=== === {text} === ===")
    logger.info("")

def print_minor_header(logger, text):
    """
    Logs a minor header for small process steps.

    Workflow:
        1. Format minor header text.
        2. Log the minor header.

    Args:
        logger (logging.Logger): Logger instance.
        text (str): Minor header text to display.

    Returns:
        None

    Notes:
        - Used for marking small steps or details in logs.
    """
    # === STEP 1: FORMAT & LOG MINOR HEADER ======================================
    logger.info(f"=== {text} ===")


# ----------------------------------------------------------------------
# 1. Load Functions
# ----------------------------------------------------------------------

def update_simple_fields(logger, task, model_obj, new_data, model_cls, changes_dict):
    """
    Compares and updates simple scalar fields on the model.
    Records changes in changes_dict, in the same format as sync_related.
    """
    for field, new_value in new_data.items():
        if not hasattr(model_cls, field):
            task.increment_errors(
                logger, f"Unknown field {field} for model {model_cls.__name__}"
            )
            continue

        old_value = getattr(model_obj, field)
        if new_value != old_value:
            setattr(model_obj, field, new_value)
            changes_dict[field] = [{"updated": {"field": field, "old": old_value, "new": new_value}}]

    if changes_dict:
        model_obj.save()


def sync_related(
        existing_qs,       # Django queryset
        incoming_list,     # list of dicts from the staging tables
        key,               # unique key (field name, or a function of an object/dict)
        fields,            # fields to compare
        create_fn,         # creates (or links) the object for a dict
        delete_fn          # deletes (or unlinks) an object
    ):
    """
    Synchronizes related objects (1-to-many or many-to-many).
    Returns the changes: a list of {"created": item}, {"deleted": key} and
    {"updated": {"field", "old", "new"}}.
    """
    changes = []
    if callable(key):
        get_existing = get_incoming = key
    else:
        def get_existing(obj): return getattr(obj, key)
        def get_incoming(item): return item[key]
    existing_map = {get_existing(obj): obj for obj in existing_qs}
    incoming_map = {get_incoming(item): item for item in incoming_list}

    for k, obj in existing_map.items():
        if k not in incoming_map:
            delete_fn(obj)
            changes.append({"deleted": k})

    for k, item in incoming_map.items():
        if k not in existing_map:
            create_fn(item)
            changes.append({"created": item})
            continue
        obj = existing_map[k]
        for f in fields:
            old, new = getattr(obj, f), item.get(f)
            if old != new:
                setattr(obj, f, new)
                obj.save()
                changes.append({"updated": {"field": f, "old": old, "new": new}})

    return changes


def flatten_changes(changes):
    """
    (old_value, new_value, kind) of one audit log entry for a field's changes; kind is
    "Create", "Delete" or "Update".
    """
    old, new = [], []
    for change in changes:
        if "created" in change:
            new.append(change["created"])
        elif "deleted" in change:
            old.append(change["deleted"])
        else:
            old.append(change["updated"]["old"])
            new.append(change["updated"]["new"])
    if len(old) <= 1 and len(new) <= 1:
        old, new = (old[0] if old else None), (new[0] if new else None)
    kind = "Create" if all("created" in c for c in changes) else \
           "Delete" if all("deleted" in c for c in changes) else "Update"
    return old, new, kind


def add_many_to_many(item_list, model, field, relation_manager):
    """Creates or fetches the object for each dict by one identifying field, and links it."""
    for item in item_list:
        obj, _ = model.objects.get_or_create(**{field: item[field]})
        relation_manager.add(obj)

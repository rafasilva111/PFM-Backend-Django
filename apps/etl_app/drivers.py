"""
Per-process registry of the Selenium drivers a task has started.

Celery runs one task per pool process, so every driver registered here belongs to
the task running in this process. They are quit when the task ends (``quit_all``
in a ``finally``) and when the process receives SIGTERM because the task was
revoked (see ``worker_signals``). Browsers of other tasks are never touched.
"""

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_drivers = set()


def register(driver):
    with _lock:
        _drivers.add(driver)
    original_quit = driver.quit

    def quit_and_unregister():
        try:
            original_quit()
        finally:
            with _lock:
                _drivers.discard(driver)

    driver.quit = quit_and_unregister
    return driver


def quit_all():
    with _lock:
        drivers = list(_drivers)
    for driver in drivers:
        try:
            driver.quit()
        except Exception:
            logger.warning("Could not quit a Selenium driver cleanly", exc_info=True)
    with _lock:
        _drivers.clear()

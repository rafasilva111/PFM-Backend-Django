import logging
import os
import signal
import threading

from celery.signals import worker_process_init

from apps.etl_app import drivers

logger = logging.getLogger(__name__)
stop_thread_event = threading.Event()


@worker_process_init.connect
def install_sigterm_cleanup(**kwargs):
    """
    When a task is revoked with terminate=True its pool process gets SIGTERM.
    Quit that process's own browsers first, then let the original handler (or the
    default action) end the process.
    """
    previous = signal.getsignal(signal.SIGTERM)

    def handler(signum, frame):
        stop_thread_event.set()
        drivers.quit_all()
        if callable(previous):
            previous(signum, frame)
        else:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            os.kill(os.getpid(), signal.SIGTERM)

    signal.signal(signal.SIGTERM, handler)

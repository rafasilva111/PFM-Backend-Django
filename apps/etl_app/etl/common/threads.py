from concurrent.futures import ThreadPoolExecutor

from django.db import connections


class DatabaseThreadPoolExecutor(ThreadPoolExecutor):
    """
    A thread pool for work that uses the ORM. Django connections belong to a thread and
    are only closed for requests and Celery tasks, so each job closes the ones it opened.
    """

    def submit(self, fn, /, *args, **kwargs):
        def job():
            try:
                return fn(*args, **kwargs)
            finally:
                connections.close_all()

        return super().submit(job)

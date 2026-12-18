"""
WebSocket consumers that stream ETL task / job log files to the dashboard.

Only authenticated users with the matching ``etl_app`` view permission may
connect. File reads run in a worker thread so the event loop is never blocked,
and the streaming coroutine is cancelled when the client disconnects.
"""

import asyncio
import logging
import os

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

logger = logging.getLogger('django.channels.server')

POLL_INTERVAL_SECONDS = 1


class LogStreamConsumer(AsyncJsonWebsocketConsumer):
    """
    Base consumer: authorizes the user, resolves a log path, then tails the file.

    Subclasses define ``permission`` and implement ``get_log_path()`` (and may set
    ``group_name`` to also receive channel-layer events).
    """

    permission = None
    group_name = None

    async def get_log_path(self):
        raise NotImplementedError

    @database_sync_to_async
    def _has_permission(self, user):
        return bool(user and user.is_authenticated and user.is_active and user.has_perm(self.permission))

    async def connect(self):
        self._stream_task = None
        self._log_file = None

        if not await self._has_permission(self.scope.get("user")):
            await self.close(code=4403)
            return

        log_path = await self.get_log_path()
        if not log_path or not await asyncio.to_thread(os.path.isfile, log_path):
            logger.warning("Log file not found: %s", log_path)
            await self.close()
            return

        if self.group_name:
            await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        self._log_file = await asyncio.to_thread(open, log_path, 'r')
        await asyncio.to_thread(self._log_file.seek, 0, os.SEEK_END)
        self._stream_task = asyncio.create_task(self._stream_log_data())

    async def _stream_log_data(self):
        try:
            while True:
                line = await asyncio.to_thread(self._log_file.readline)
                if line:
                    await self.send_json({"type": "log_line", "line": line})
                else:
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Error while streaming log data")
            await self.close()

    async def disconnect(self, close_code):
        if self._stream_task is not None:
            self._stream_task.cancel()
            try:
                await self._stream_task
            except (asyncio.CancelledError, Exception):
                pass
            self._stream_task = None

        if self._log_file is not None:
            await asyncio.to_thread(self._log_file.close)
            self._log_file = None

        if self.group_name:
            await self.channel_layer.group_discard(self.group_name, self.channel_name)


class TaskLogConsumer(LogStreamConsumer):
    """Streams the log of one Task and forwards ``celery_task_update`` events."""

    permission = "etl_app.can_view_task"

    async def get_log_path(self):
        from apps.etl_app.models import Task

        task_id = self.scope['url_route']['kwargs']['task_id']
        task = await Task.objects.filter(id=task_id).afirst()
        if task is None:
            return None
        self.group_name = f"task_{task.id}"
        return task.log_path

    async def celery_task_update(self, event):
        await self.send_json({"type": "task_update", "data": event})


class JobLogConsumer(LogStreamConsumer):
    """Streams the log of one Job."""

    permission = "etl_app.can_view_job"

    async def get_log_path(self):
        from apps.etl_app.models import Job

        job_id = self.scope['url_route']['kwargs']['job_id']
        job = await Job.objects.filter(id=job_id).afirst()
        return job.log_path if job else None

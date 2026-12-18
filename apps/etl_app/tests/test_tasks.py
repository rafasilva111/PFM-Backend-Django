from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from apps.etl_app.models import Task
from apps.etl_app.tasks import REAPER_SUSPECTS_CACHE_KEY, _launch_task, _reap_zombie_tasks
from apps.user_app.models import Company


def make_task(company, celery_task_id, started_minutes_ago=60, status=Task.Status.RUNNING):
    task = Task.objects.create(company=company, type=Task.TaskType.EMPTY, celery_task_id=celery_task_id)
    Task.objects.filter(pk=task.pk).update(
        status=status, started_at=timezone.now() - timedelta(minutes=started_minutes_ago)
    )
    task.refresh_from_db()
    return task


class ReapZombieTasksTest(TestCase):
    def setUp(self):
        cache.delete(REAPER_SUSPECTS_CACHE_KEY)
        self.company = Company.objects.create(name="Reaper Co", imgs_bucket="x")

    def reap(self, active):
        with patch("apps.etl_app.tasks.app.control.inspect") as inspect, \
             patch.object(Task, "cancel", autospec=True) as cancel:
            inspect.return_value.active.return_value = active
            count = _reap_zombie_tasks()
        return count, cancel

    def test_skips_when_workers_do_not_answer(self):
        make_task(self.company, "zombie")
        for active in (None, {}):
            count, cancel = self.reap(active)
            self.assertEqual(count, 0)
            cancel.assert_not_called()

    def test_needs_two_consecutive_misses(self):
        task = make_task(self.company, "zombie")
        busy_worker = {"worker1": [{"id": "other"}]}

        count, cancel = self.reap(busy_worker)
        self.assertEqual(count, 0)
        cancel.assert_not_called()

        count, cancel = self.reap(busy_worker)
        self.assertEqual(count, 1)
        cancel.assert_called_once_with(task)

    def test_suspect_that_reappears_is_forgiven(self):
        make_task(self.company, "slow")
        self.reap({"worker1": []})
        count, cancel = self.reap({"worker1": [{"id": "slow"}]})
        self.assertEqual(count, 0)
        count, cancel = self.reap({"worker1": []})
        self.assertEqual(count, 0)
        cancel.assert_not_called()

    def test_only_missing_tasks_across_workers_are_reaped(self):
        make_task(self.company, "id1")
        make_task(self.company, "id2")
        t3 = make_task(self.company, "id3")
        active = {"worker1": [{"id": "id1"}], "worker2": [{"id": "id2"}]}
        self.reap(active)
        count, cancel = self.reap(active)
        self.assertEqual(count, 1)
        cancel.assert_called_once_with(t3)

    def test_recently_started_tasks_are_not_reaped(self):
        make_task(self.company, "fresh", started_minutes_ago=1)
        self.reap({"worker1": []})
        count, cancel = self.reap({"worker1": []})
        self.assertEqual(count, 0)
        cancel.assert_not_called()


class TaskStateTest(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="State Co", imgs_bucket="x")

    def test_plain_save_does_not_overwrite_status(self):
        task = make_task(self.company, "abc")
        stale = Task.objects.get(pk=task.pk)
        Task.objects.filter(pk=task.pk).update(status=Task.Status.CANCELED)

        stale.items_processed = 5
        stale.save()

        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.CANCELED)
        self.assertEqual(task.items_processed, 5)

    def test_launch_task_skips_cancelled_task(self):
        task = make_task(self.company, "abc", status=Task.Status.CANCELED)
        self.assertIsNone(_launch_task(task.id))
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.CANCELED)

    def test_launch_task_skips_deleted_task(self):
        self.assertIsNone(_launch_task(999999))

    def test_pause_only_from_running(self):
        task = make_task(self.company, "abc", status=Task.Status.FINISHED)
        with patch("apps.etl_app.models.AsyncResult") as result:
            task.pause()
            result.assert_not_called()
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.FINISHED)

    def test_finish_does_not_revoke_itself(self):
        task = make_task(self.company, "abc")
        with patch("apps.etl_app.models.AsyncResult") as result:
            task.finish()
            result.assert_not_called()
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.FINISHED)
        self.assertIsNotNone(task.duration)

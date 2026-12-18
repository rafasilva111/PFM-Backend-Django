"""
Per-task SQLite files for the ETL staging tables.

The ``etl_extract`` and ``etl_transform`` aliases have no fixed file: a task points
them at its own file before using the staging models. A worker process runs one task
at a time, so the aliases are process-wide, like the thread pools that use them.
"""

import os

from django.db import connections

from apps.etl_app.staging.router import STAGING_DBS


class StagingError(Exception):
    """The staging file a task depends on is missing."""


def configure_connection(sender, connection, **kwargs):
    """WAL lets the worker threads read while one of them writes."""
    if connection.alias in STAGING_DBS:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL")


def close_staging_db(alias):
    """Flush the WAL into the main file and close this thread's connection."""
    connection = connections[alias]
    if connection.connection is not None:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA wal_checkpoint(FULL)")
    connection.close()


def open_staging_db(alias, path, models, reset=False):
    """Point ``alias`` at the SQLite file ``path`` and create the missing tables."""
    connection = connections[alias]
    # The same dict is used by the connections the worker threads open later. Set the
    # name before closing: Django ignores close() while the name is an in-memory one.
    connections.settings[alias]["NAME"] = connection.settings_dict["NAME"] = path
    connection.close()
    if reset:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)

    existing = set(connection.introspection.table_names())
    with connection.schema_editor() as editor:
        for model in models:
            if model._meta.db_table not in existing:
                editor.create_model(model)
    return connection


def discard_after(model, step):
    """
    Delete the rows past ``step`` before resuming a task. Ids are compared with the
    task's step, so the id counter has to go back too.
    """
    model.objects.filter(id__gt=step).delete()
    table = model._meta.db_table
    connection = connections[model.staging_db]
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'")
        if cursor.fetchone():
            quoted = connection.ops.quote_name(table)
            cursor.execute(
                f"UPDATE sqlite_sequence SET seq = (SELECT COALESCE(MAX(id), 0) FROM {quoted}) WHERE name = %s",
                [table],
            )

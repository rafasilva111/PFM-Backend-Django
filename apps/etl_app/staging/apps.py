from django.apps import AppConfig


class EtlStagingConfig(AppConfig):
    """Tables the ETL keeps between steps, in one SQLite file per task (see db.py)."""
    name = "apps.etl_app.staging"
    label = "etl_staging"
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from django.db.backends.signals import connection_created
        from apps.etl_app.staging.db import configure_connection
        connection_created.connect(configure_connection, dispatch_uid="etl_staging_pragmas")

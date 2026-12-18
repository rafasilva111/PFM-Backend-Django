EXTRACT_DB = "etl_extract"
TRANSFORM_DB = "etl_transform"
STAGING_DBS = (EXTRACT_DB, TRANSFORM_DB)


class StagingRouter:
    """Sends staging models to their SQLite alias, and keeps migrations off those files."""

    def _alias(self, model):
        return getattr(model, "staging_db", None)

    def db_for_read(self, model, **hints):
        return self._alias(model)

    def db_for_write(self, model, **hints):
        return self._alias(model)

    def allow_relation(self, obj1, obj2, **hints):
        a, b = self._alias(obj1), self._alias(obj2)
        return a == b if (a or b) else None

    def allow_migrate(self, db, app_label, **hints):
        # The staging tables are created per task by db.open_staging_db().
        if db in STAGING_DBS or app_label == "etl_staging":
            return False
        return None

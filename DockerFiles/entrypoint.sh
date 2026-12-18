#!/bin/sh
# Entrypoint of every GoodBites container: optionally sets the app up, then runs
# the container's command.
#
#   RUN_SETUP=1       wait for Postgres, migrate, and create what the app needs.
#                     Set it on one service only (django); the others wait for it.
#   SEED_DATA=1       also create the TestingAccount* users. Their passwords are in
#                     the public repository and one is a superuser: local use only.
#
# Every step can be repeated, so it runs on each start.
set -eu

log() { echo "[entrypoint] $*"; }

# Seed data is not needed to serve the app: a failure is reported, not fatal.
optional() {
    "$@" || log "WARNING: '$*' failed, continuing without it."
}

wait_for_database() {
    log "Waiting for Postgres..."
    python - <<'PY'
import os, sys, time
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.db import OperationalError, connection

deadline = time.monotonic() + 60
while True:
    try:
        connection.ensure_connection()
        break
    except OperationalError as error:
        if time.monotonic() > deadline:
            sys.exit(f"[entrypoint] Postgres is not reachable after 60 s: {error}")
        time.sleep(1)
PY
}

setup() {
    wait_for_database

    log "Applying migrations..."
    python manage.py migrate --noinput

    log "Creating the default company..."
    python manage.py create_default_company

    if [ -n "${AUTOMATION_ACCOUNT_DEFAULT_USER_PASSWORD:-}" ]; then
        log "Creating the ETL automation account..."
        optional python manage.py create_staging_automation_account
    fi

    if [ -n "${COMPANY_PINGO_DOCE_DEFAULT_USER_PASSWORD:-}" ] && [ -n "${COMPANY_CONTINENTE_DEFAULT_USER_PASSWORD:-}" ]; then
        log "Creating the Pingo Doce and Continente companies..."
        optional python manage.py create_staging_companies
    fi

    if [ "${SEED_DATA:-0}" = "1" ]; then
        log "Creating the test users..."
        optional python manage.py create_test_users
    fi

    # Last: it also puts every existing user in the group of their type.
    log "Creating the permission groups..."
    python manage.py create_groups

    log "Setup finished."
}

if [ "${RUN_SETUP:-0}" = "1" ]; then
    setup
fi

exec "$@"

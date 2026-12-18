# One image definition for every service.
#   web    -> gunicorn + uvicorn workers (HTTP and WebSockets), no browsers
#   worker -> Celery worker / beat / flower, with Firefox ESR + geckodriver
#             (Selenium) and Playwright Chromium for the scrapers
# Build: docker build -f DockerFiles/Dockerfile --target web .

# ---------------------------------------------------------------------------
FROM python:3.12.11-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system app && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY requirements/base.txt requirements/base.txt
RUN pip install --require-hashes -r requirements/base.txt

COPY --chown=app:app . .

# Writable runtime directories (mounted as volumes in compose)
RUN mkdir -p logs staticfiles apps/etl_app/logs \
        apps/etl_app/etl/extract/ingredient/continente/dbs \
        apps/etl_app/etl/extract/recipe/continente/dbs \
        apps/etl_app/etl/transform/recipe/continente/dbs \
        apps/etl_app/etl/transform/ingredient/continente/dbs \
    && chown -R app:app logs staticfiles apps/etl_app/logs apps/etl_app/etl

# Sets the app up first when RUN_SETUP=1, then runs the CMD.
ENTRYPOINT ["sh", "/app/DockerFiles/entrypoint.sh"]

# ---------------------------------------------------------------------------
FROM base AS web

RUN SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput \
    && chown -R app:app staticfiles

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS -H "Host: localhost" http://127.0.0.1:8000/health || exit 1

# 2*CPU+1 is the usual starting point; the Channels layer is on Redis so
# several workers share WebSocket groups.
CMD ["sh", "-c", "exec gunicorn config.asgi:application -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000 --workers ${WEB_CONCURRENCY:-3} --timeout 60"]

# ---------------------------------------------------------------------------
FROM base AS worker

ARG TARGETARCH
ARG GECKODRIVER_VERSION=v0.36.0
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN apt-get update \
    && apt-get install -y --no-install-recommends firefox-esr fonts-freefont-ttf \
        # Playwright's bundled Node needs it; the slim image does not ship it.
        libatomic1 \
    && case "${TARGETARCH:-amd64}" in arm64) GD_ARCH=linux-aarch64 ;; *) GD_ARCH=linux64 ;; esac \
    && curl -fsSL "https://github.com/mozilla/geckodriver/releases/download/${GECKODRIVER_VERSION}/geckodriver-${GECKODRIVER_VERSION}-${GD_ARCH}.tar.gz" \
        | tar -xz -C /usr/local/bin geckodriver \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

USER app

CMD ["sh", "-c", "exec celery -A config.celery worker --loglevel=INFO --concurrency=${CELERY_CONCURRENCY:-4}"]

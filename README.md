# 🍽️ GoodBites Backend

Welcome to the backend of **GoodBites**, a modern food-focused platform designed for real-time interaction and efficient task processing.  
This backend is built with Django, PostgreSQL, Celery, Redis, and Channels, and is fully containerized using Docker for ease of development and deployment.

---

## 🔧 Tech Stack

| Technology     | Description                                                                  |
|----------------|------------------------------------------------------------------------------|
| **Django**     | High-level Python web framework for rapid development and clean architecture |
| **Firebase**   | Optional integration for push notifications, analytics, or storage           |
| **PostgreSQL** | Reliable and powerful open-source relational database                        |
| **Celery**     | Asynchronous task queue for background processing and scheduling             |
| **RabbitMQ**   | Celery message broker                                                        |
| **Redis**      | Cache, rate limiting and the Channels (WebSocket) layer                      |
| **Channels**   | Adds WebSocket and async support to Django for real-time features            |
| **Docker**     | Ensures consistent environments for development, testing, and deployment     |
| **WSL**        | Linux environment on Windows for native-like Docker and development support  |
| **VS Code**    | Optional IDE integration for streamlined development                         |

---

## ✨ General Features

- 🔐 **User Authentication & Permissions**
- 🔄 **Real-time Updates via WebSockets**
- 🧠 **Asynchronous Tasks with Celery + Redis**
- 🗓️ **Scheduled Jobs with Celery Beat**
- 🛠️ **Powerful Django Admin Dashboard**
- 🛠️ **ETL Functionality for Data Extraction, Transformation & Loading Workflows**
- 🌐 **Automated Web Scraping with Selenium & BeautifulSoup for Dynamic and Static Content**
- 📦 **Containerized for Easy Setup and Deployment**
- 🔍 **API-ready Architecture (REST)**
- 🧪 **Integrated Testing Tools (Pytest, unittest)**
- 📚 **Well-Structured Developer Documentation with Sphinx**
- 🌐 **DNS Configuration and HTTPS Support for Secure Production Deployment (NameCheap)**
- 📧 **Email Integration for Notifications, Verification & Password Reset (MailTrap)**
- 🔐 **Brute-force protection: rate limits on API login/registration and on the dashboard login and password reset**

## ✨ App Features

- 👤 **User Management (Create, Update, Delete, Block)**
- 🛡️ **Group/Permissions Management**
- ✅ **Task Management**
- 🧑‍💼 **Jobs Management**
- 📖 **Recipes Management**
- 🥕 **Ingredients Management**
- 📅 **Calendar Management**
- 🛒 **Shopping Lists Management**
- 📲 **Notification Lists Management**


🛠️ Management refers to full CRUD operations (Create, Read, Update, Delete), along with essential supporting functionality such as filtering, searching, sharing, notifications, role-based access control, and any additional domain-specific features required for each entity.

---

## 🧰 Prerequisites

- Python 3.12
- PostgreSQL (via Docker or local)
- Redis (via Docker or local)
- RabbitMQ (via Docker or local)
- Docker + Docker Compose
- [WSL](https://learn.microsoft.com/en-us/windows/wsl/) for Windows users
- [VS Code](https://code.visualstudio.com/) (optional but recommended)

---

## ⚙️ Local Development Setup

### 1. Setup WSL + System Dependencies

```bash
wsl
sudo apt update
sudo apt install -y python3.12 python3.12-venv libpq-dev gcc postgresql redis rabbitmq-server
```

#### 1.2. If you encounter errors like:

```
E: Unable to locate package python3.10
E: Couldn't find any package by glob 'python3.10'
E: Unable to locate package python3.10-venv
E: Couldn't find any package by glob 'python3.10-venv'
```

#### Run the following commands first:

```bash
sudo apt install -y software-properties-common
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt update
```

### 2. Clone the Repository

```bash
git clone https://github.com/rafasilva111/PFM-Backend-Django.git
cd PFM-Backend-Django
```

### 3. Create and Activate Virtual Environment

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements/dev.txt   # runtime + test tooling (requirements/base.txt is runtime only)
pre-commit install                    # runs ruff on every commit
```

### 4. Setup Environment Variables

Copy `.env.example` to `.env` and fill it in. It lists every variable the code
reads. At minimum set `SECRET_KEY`, `POSTGRES_PASSWORD`, and `ENVIRONMENT=dev`
for local work (the default is `production`, which turns on HTTPS-only cookies,
SSL redirects and HSTS).

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"   # paste as SECRET_KEY
```

### 5. Run Database Service

```bash
sudo service postgresql start
```

### 6. Create PostgreSQL User

```bash
sudo -u postgres psql
```

```sql
\password ( use the POSTGRES_PASSWORD from your .env )
```

```sql
\q
```

### 7. Create Database

```bash
psql -U postgres -h localhost
```

```sql
CREATE DATABASE goodbites;
```

### 8. Run Redis Service

```bash
sudo service redis-server start
```

### 9. Run RabbitMQ Service

```bash
sudo service rabbitmq-server start
```

### 10. Run Celery Workers ( open new terminal )

```bash
celery -A config.celery worker --loglevel=info
```

### 11. Run Celery Beat Scheduler ( open new terminal )

```bash
celery -A config.celery beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

### 12. Run the Development Server

```bash
python manage.py migrate
python manage.py create_groups              # permission groups for every user type
python manage.py create_default_configs     # default company and configuration
python manage.py runserver
```

Optional seed data:

| Command | What it creates | Needs |
|---|---|---|
| `create_staging_automation_account` | the ETL automation account | `AUTOMATION_ACCOUNT_DEFAULT_USER_PASSWORD` |
| `create_staging_companies` | Pingo Doce / Continente company accounts | `COMPANY_*_DEFAULT_USER_PASSWORD` |
| `create_test_users` | one account per user type, with the passwords in `apps/common/tests/constants.py` | refuses to run with `ENVIRONMENT=production` |

### Who can use the dashboard

The web dashboard is for staff only. Superusers, `is_staff` users, and users whose
type is App Admin, App Staff, Company Admin or Company Staff can log in. Anyone
else is logged out and sent back to the login page (`apps/common/access.py`).
What each type can do comes from its permission group (`apps/user_app/constants.py`,
applied by `create_groups`). Mobile users use the REST API (`/api/v1/`) with JWTs.

The Swagger UI (`/api/v1/swagger/`) and the Sphinx docs (`/docs/`) need a staff
login unless `PUBLIC_API_DOCS=1` (the default when `DEBUG` is on).

---

## 🐳 Docker Setup

One multi-stage `DockerFiles/Dockerfile` builds two images: `web` (gunicorn +
uvicorn workers, no browsers) and `worker` (Celery worker, beat and Flower, with
Firefox ESR + geckodriver and Playwright Chromium). Containers run as a non-root
user, and `.dockerignore` keeps `.env`, secrets, `venv/` and `.git/` out of the images.

### 1. Configure

```bash
cp .env.example .env        # fill in every "required" value
```

Production also needs `REDIS_PASSWORD`, `RABBITMQ_DEFAULT_USER` / `RABBITMQ_DEFAULT_PASS`,
`FLOWER_BASIC_AUTH`, `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`. Put the Firebase
service-account JSON at `apps/common/secrets/` (mounted read-only).

### 2. TLS certificates

For local testing, `sh generate_ssl_secrets.sh` creates a self-signed certificate.
In production use a real certificate (for example Let's Encrypt via certbot) at
`nginx/ssl-secrets/ssl_domain_chain.crt` and `nginx/ssl-secrets/ssl_domain.key`.

### 3. Run

```bash
# Production: only nginx (80/443) is published
docker compose up -d --build

# Local development: also publishes Django, Postgres, RabbitMQ, Redis and Flower
# on 127.0.0.1, mounts the source tree and runs runserver
docker compose -f docker-compose.yaml -f docker-compose.dev.yaml up --build
```

A one-shot `migrate` service runs `migrate`, `collectstatic` and `create_groups`
before the app services start. Postgres, RabbitMQ and Redis have health checks
that the app services wait on. `/health` checks the database. Flower is never
published: reach it with an SSH tunnel, or through the dev override on
http://127.0.0.1:5555 (basic auth from `FLOWER_BASIC_AUTH`).

> **Postgres upgrade:** the stack stays on Postgres 13 so the existing volume keeps
> working. Postgres 13 is end-of-life. To move to 17: `docker compose exec postgresql
> pg_dumpall -U postgres > backup.sql`, change the image to `postgres:17`, start on a new
> volume, then restore with `psql -U postgres -f backup.sql`.

---

## 🧪 Testing

Tests need a Postgres database (the test runner creates `test_goodbites`):

```bash
docker compose -f docker-compose.yaml -f docker-compose.dev.yaml up -d postgresql
export SECRET_KEY=dev-only POSTGRES_HOST=localhost POSTGRES_PASSWORD=<from .env> ENVIRONMENT=dev
pytest                      # live-scraper tests are deselected
pytest -m network           # only the tests that scrape continente.pt
ruff check .                # the same lint gate CI runs
```

CI (`.github/workflows/ci.yml`) runs ruff, `manage.py check --deploy`,
`makemigrations --check`, the test suite against a Postgres service, and
`pip-audit` on the pinned dependencies.

### Dependencies

Edit `requirements/base.in` (runtime), `dev.in` or `docs.in`, then recompile the
hashed lockfiles:

```bash
uv pip compile requirements/base.in -o requirements/base.txt --python-version 3.12 --generate-hashes
uv pip compile requirements/dev.in  -o requirements/dev.txt  --python-version 3.12 --generate-hashes
uv pip compile requirements/docs.in -o requirements/docs.txt --python-version 3.12 --generate-hashes
```

---

## 📁 VS Code Integration (Optional)

Use `.vscode/launch.json` for debugging and development directly from VS Code. Enable `devcontainers` if using Remote - WSL or Docker.

---

## 💡 Useful Commands

```bash
# Celery workers and beat scheduler
celery -A config.celery worker --loglevel=info
celery -A config.celery beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler

# Access PostgreSQL
psql -U postgres -h localhost -d goodbites

# Access Django shell
docker compose exec django python manage.py shell
```

---

## 📜 License

© 2025 GoodBites. All rights reserved.

This software and all associated files are the exclusive property of Rafael Silva.  
Unauthorized copying, distribution, use, or modification of any part of this project is strictly prohibited without prior written permission.

This code is licensed for private use only.  
Commercial or public use, including derivative works, is not allowed.
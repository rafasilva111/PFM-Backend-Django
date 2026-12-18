# PFM-Backend: Code Audit Report

| | |
|---|---|
| **Project** | ProjectFoodManager / GoodBites backend (Django 5.0, DRF, Celery, Channels; ~30.4k Python LOC without migrations, 599 tracked files without `staticfiles/`) |
| **Branch / commit** | `master` @ `0a261cc` ("update"), plus the uncommitted ETL changes in the working tree |
| **Date** | 2026-12-17 |
| **Scope** | Security and privacy, correctness, architecture and ETL concurrency, performance, dead code, duplication, naming and normalization, build/deployment and dependencies, testing |
| **Method** | Manual review of settings, URL routing, auth, every REST API view, the web dashboard views, the WebSocket consumers, the Celery/ETL task engine, Docker/compose/nginx and CI. Representative review of the ETL extract/transform/load code. Scripted scans: `ruff` (pyflakes plus selected bandit/bugbear rules: 919 findings), `vulture` for dead code, a git-history scan for secrets, and an attempted `pytest` run. |

> Paths are relative to the repository root. Line numbers refer to the working tree on 2026-12-17 (`0a261cc` plus uncommitted changes to `apps/etl_app/*`).
> **The GitHub repository `rafasilva111/PFM-Backend-Django` is public**, so everything in the repo and its history should be treated as published.

---

## Impact levels

| Level | Meaning |
|---|---|
| 🔴 **Critical** | Exploitable security flaw, leaked credential, or remote takeover of data or infrastructure. Fix before the next deploy. |
| 🟠 **High** | An endpoint or feature that is broken in normal use, or a serious security/privacy weakness. |
| 🟡 **Medium** | Wrong behaviour in edge cases, maintainability debt that already causes bugs, or measurable performance cost. |
| 🔵 **Low** | Code hygiene, minor inefficiency, inconsistency. |
| ⚪ **Info** | Observation or recommendation; no direct defect. |

## Summary

| Category | 🔴 | 🟠 | 🟡 | 🔵 | ⚪ | Total |
|---|---|---|---|---|---|---|
| 1. Security and privacy | 4 | 7 | 6 | 2 | 0 | 19 |
| 2. Correctness and bugs | 0 | 8 | 6 | 3 | 0 | 17 |
| 3. Architecture, concurrency and ETL | 0 | 3 | 6 | 1 | 0 | 10 |
| 4. Performance and optimization | 0 | 1 | 4 | 2 | 0 | 7 |
| 5. Dead code | 0 | 0 | 2 | 4 | 0 | 6 |
| 6. Code duplication | 0 | 1 | 3 | 1 | 0 | 5 |
| 7. Naming and normalization | 0 | 0 | 3 | 3 | 0 | 6 |
| 8. Build, deployment and dependencies | 0 | 1 | 3 | 2 | 0 | 6 |
| 9. Testing, CI and docs | 0 | 2 | 1 | 0 | 1 | 4 |
| **Total** | **4** | **23** | **34** | **18** | **1** | **80** |

### Top 10 to fix first

1. **SEC-01**: The JWT signing key is the literal `"your-signing-key"` in a public repo, so anyone can mint a valid token for any user.
2. **SEC-02**: A Firebase service-account private key is in public git history. Skip this one
3. **SEC-03**: Anyone can self-register, log into the dashboard, and then delete or force-start ETL jobs and download task logs and SQL dumps.
4. **SEC-04**: Production compose publishes Postgres, Redis, RabbitMQ (`guest:guest`), Flower and Django's port 8000 directly to the internet.
5. **SEC-07**: Any logged-in user can read any other user's email, birth date, weight, height, sex and FCM token.
6. **BLD-01**: Django is pinned to `5.0` (5.0.0): an end-of-life series, and missing every 5.0.x security release.
7. **SEC-11**: Stored XSS in the admin dashboard through scraped content rendered with `|safe` / `mark_safe`.
8. **SEC-10**: The WebSocket log streams have no authentication.
9. **ARC-02**: The zombie reaper can cancel every healthy running task every 10 minutes.
10. **TST-02**: CI cannot pass (no database, missing plugin, retired action), so nothing gates `master`.

---

## 1. Security and privacy

### SEC-01 🔴 Hard-coded JWT signing key in a public repository
- **Location:** `config/settings.py:145` (`"SIGNING_KEY": "your-signing-key"`, `"ALGORITHM": "HS256"`).
- **Problem:** SimpleJWT signs and verifies every access and refresh token with this constant. Anyone who has read the repo can create a token with `{"user_id": <any id>, "token_type": "access"}` and call every `/api/v1/*` endpoint as that user, including superusers. Rotating `SECRET_KEY` does not help, because this key is independent of it.
- **Solution:** Remove `SIGNING_KEY` from the dict, which makes it default to `SECRET_KEY`, or load a dedicated `JWT_SIGNING_KEY` from the environment and refuse to start when it is missing. Deploying the new key invalidates every issued token, which is the intended effect. Flush the `token_blacklist` tables afterwards.
- **Impact:** 🔴 Critical

### SEC-02 🔴 Firebase service-account private key in git history
- **Location:** `apps/common/keys/projetofoodmanager-firebase.json` (a `"type": "service_account"` JSON with `private_key_id` / `private_key`), added in `c06dae6` (2024-05-31) and deleted in `16e668a` (2024-07-20). `apps/common/keys/firebase.py` (Firebase web config) was tracked until `74c3be6`. `.env` and `.env.dev` were committed in `3779f72` and removed in `256f65f`.
- **Problem:** The repository is public, so the service-account key is still downloadable from history. A service-account key grants admin access to the Firebase project (Storage, Firestore, Auth, FCM) and bypasses all security rules. The current code loads a *different* key file (`apps/common/secrets/project-food-manager-firebase.json`, correctly ignored), which suggests the project moved. If the old `projetofoodmanager` project is still alive, the key may still work.
- **Solution:** In Google Cloud IAM, delete the leaked key (and every key on that service account), then check the audit logs for use since 2024-05-31. If the old project is unused, delete it. Rewrite history with `git filter-repo --path apps/common/keys --invert-paths` and force-push. Treat any value from the old `.env` files that is still in use as compromised.
- **Impact:** 🔴 Critical
- **state:** Skip this one

### SEC-03 🔴 Any self-registered user can operate the ETL system and download its data
- **Location:**
  - Public sign-up: `apps/common/urls.py` `register` → `RegisterView` (`apps/user_app/views.py:204`), and `POST /api/v1/auth` (`apps/user_app/api_views.py:185`).
  - The web login (`apps/user_app/views.py:168-202`) accepts any active user.
  - No permission check at all in `job_disable`, `job_enable`, `job_force_start`, `job_delete`, `job_log_download`, `job_issues_data` (`apps/etl_app/views.py:698-830`), `download_log` / `download_db` (`:1302-1356`), the dashboard (`apps/common/views.py:76`), or the chart endpoints.
- **Problem:** Anyone on the internet can create an account, log into the dashboard, and then delete jobs (which also deletes their periodic tasks and conditions), enable/disable or force-start scraping jobs, and download every task log and SQLite dump. Even the job docstrings say that a permission is required, but the code never checks one.
- **Solution:** Add `@permission_required("etl_app.can_…", raise_exception=True)` to every action (see SEC-05 for the correct app label). Only allow staff/company accounts into the web dashboard: check `user.is_staff` or group membership in `LoginView.post`, and use a custom `LoginRequiredMixin` that does the same. Remove or invite-gate the public web `RegisterView`; app users should only exist through the API.
- **Impact:** 🔴 Critical

### SEC-04 🔴 Production compose exposes databases, brokers and admin tools to the internet
- **Location:** `docker-compose.prod.yaml` (`ports:` on `postgresql` 5432, `redis` 6379, `rabbitmq` 5672 + 15672, `flower` 5555, `django` 8000). Related: `config/settings.py:320` (`amqp://guest:guest@…`), `:161` (`POSTGRES_PASSWORD` default `"password"`).
- **Problem:**
  - **RabbitMQ:** the official image accepts `guest:guest` from remote hosts, and the code hard-codes those credentials. Anyone who reaches port 5672 can publish arbitrary Celery messages (`_launch_job`, `kill_orphaned_firefox`, …); port 15672 is the management UI.
  - **Flower** has no authentication. It shows every task's arguments and lets anyone revoke tasks or shut down workers.
  - **Redis 5.0** has no password, and it backs the Channels layer.
  - **Postgres** is reachable with whatever is in `.env`; the fallback is `password`.
  - **Port 8000** bypasses nginx and TLS.
- **Solution:** Delete every `ports:` entry except nginx's 80/443; services already talk over `develop-net`. Give RabbitMQ a real user (`RABBITMQ_DEFAULT_USER/PASS`) and build `CELERY_BROKER_URL` entirely from the environment. Set `requirepass` on Redis. Put Flower behind nginx with basic auth (`--basic_auth`), or don't run it in production. Check the server's firewall rules too.
- **Impact:** 🔴 Critical

### SEC-05 🟠 Permission checks use labels that don't exist
- **Location:**
  - `apps/etl_app/views.py`: all ~40 checks use `"task_app.*"`, e.g. `:116`, `:160-176`, `:1210`. The models live in `etl_app`.
  - `apps/user_app/views.py:933`: `UserTableView(LoginRequiredMixin, …)` sets `permission_required`, but that attribute is only read by `PermissionRequiredMixin`.
  - `:737`: `user_app.can_resend_email` does not exist (the model defines `can_resend_invite`).
  - `:727`: `invite_delete` checks `can_delete_user`.
  - `:529`, `:595`, `:1085`: `auth.add_user` / `auth.change_user`. The user model is `user_app.User`, so those codenames are `user_app.add_user` / `user_app.change_user`.
- **Problem:** Wrong labels fail closed: only superusers can use any ETL screen, and the APP_STAFF/APP_ADMIN groups that `create_groups` builds are useless there. `UserTableView` fails open: any logged-in user (see SEC-03) can list every user, including their email addresses. Permissions are effectively "superuser or anyone", with nothing in between.
- **Solution:** Replace `task_app.` with `etl_app.` and fix the codenames. Switch `UserTableView` to `PermissionRequiredMixin`. Add one test per protected view asserting 403 without the permission and 200 with it.
- **Impact:** 🟠 High

### SEC-06 🟠 About 30 state-changing actions are GET requests (CSRF)
- **Location:** Every view decorated `@require_GET` that mutates data: `job_*`, `task_*` (`apps/etl_app/views.py`), `recipe_delete`, `audit_log_*`, `recipe_report_*` (`apps/recipe_app/views.py`), `ingredient_delete`, `user_enable/disable/delete`, `company_delete`, `invite_delete/resend` (`apps/user_app/views.py`).
- **Problem:** CSRF protection only applies to unsafe methods, and `SameSite=Lax` cookies are still sent on top-level GET navigations. A link or `<img src="https://goodbites.online/user/12/delete">` on any page an admin opens deletes data in their session.
- **Solution:** Use `@require_POST` and submit small `<form method="post">{% csrf_token %}` buttons (or `fetch` with the CSRF header) from the templates.
- **Impact:** 🟠 High

### SEC-07 🟠 Any authenticated user can read other users' personal data
- **Location:** `apps/user_app/api_views.py:403-447` (`GET /api/v1/user?id=` / `?username=` returns `UserSerializer`); `apps/user_app/serializers.py:36-40`. Also `RecipesLikedView` / `RecipesSavedView` / `RecipesCreatedView` with `user_id` (`apps/recipe_app/api_views.py:1140`, `:1277`, `:1470`).
- **Problem:** `UserSerializer` includes `email`, `birth_date`, `age`, `height`, `weight`, `sex`, `activity_level`, `user_portion` and `fmc_token`, and the view returns it for any user id, so the whole user base can be enumerated with `id=1..N`. `profile_type = PRIVATE` is never checked, and anyone's liked and saved recipes can be listed too. Health data is a GDPR special category.
- **Solution:** Return `UserSimpleSerializer` (or a public-profile serializer) for anyone except `request.user`. Respect `profile_type` in every `user_id`-filtered list. Never serialize `fmc_token` back to clients.
- **Impact:** 🟠 High

### SEC-08 🟠 Users can change their own account type, and set counters at sign-up
- **Location:** `apps/user_app/serializers.py:117-126` (`UserPatchSerializer` redefines `Meta`, which drops the parent's `read_only_fields`, and lists `'type'` as writable); `:36-43` (registration accepts `follows_c`, `followers_c`).
- **Problem:** `PATCH /api/v1/user {"type": "Premium"}` (or `"Application Admin"`) is accepted and saved. That already bypasses the premium limits on groups and shopping lists, and the forms trust it too (`apps/user_app/forms.py:245`, `:315`). Registration can also set any follower count.
- **Solution:** Remove `type` from the patch fields, and add `type`, `verified`, `follows_c`, `followers_c` to `read_only_fields` on both serializers. Prefer an explicit allow-list serializer for self-service updates.
- **Impact:** 🟠 High

### SEC-09 🟠 Missing object-level authorization (IDOR) in shopping lists and recipes
- **Location:** `apps/shopping_app/api_views.py:372` (`ShoppingList.objects.filter(group=group_id)`), `:186` (adds a list to any `group_id`); `apps/recipe_app/api_views.py:349-356` (`RecipeListView` returns every recipe, public or not).
- **Problem:** Any user can read every group's shopping lists, write lists into groups they don't belong to, and list private (`is_public=False`) recipes that `RecipeView.get` (`:145`) correctly hides.
- **Solution:** Filter by membership (`Group.objects.get(id=group_id, users=request.user)`), and add `Q(is_public=True) | Q(created_by=request.user)` to the recipe list queries. A small DRF permission class per resource stops this class of bug from coming back.
- **Impact:** 🟠 High

### SEC-10 🟠 Unauthenticated WebSockets stream task and job logs
- **Location:** `config/websocket/consumers.py:70-96`, `:156-174`; `config/asgi.py` (no `AllowedHostsOriginValidator`).
- **Problem:** `ws/task/<id>/` and `ws/job/<id>/` accept any client, logged in or not, and stream log lines live. They also accept any `Origin`, so a malicious page can open the socket with an admin's cookies (cross-site WebSocket hijacking).
- **Solution:** In `connect()`, reject unless `self.scope["user"].is_authenticated` and the user has `etl_app.can_view_task` / `can_view_job`. Wrap the router in `AllowedHostsOriginValidator`.
- **Impact:** 🟠 High

### SEC-11 🟠 Stored XSS in the dashboard through scraped content
- **Location:** `apps/etl_app/views.py:272` (`mark_safe(log_content)`); `templates/etl_app/job/detail.html:411` and `templates/etl_app/task/detail.html:333` (`{{ log|safe }}`); `templates/recipe_app/audit_log/detail.html:125`, `:133` (`old_value|…|safe`, `new_value|…|safe`).
- **Problem:** Logs and audit values contain text scraped from third-party sites (titles, descriptions, URLs, exception messages). Any `<script>` or `onerror=` in that text runs in an admin's session, which together with SEC-06 is enough for full account takeover.
- **Solution:** Remove `|safe` and `mark_safe`; `white-space: pre-wrap` already keeps the formatting. If you need colouring, escape first and then wrap known log levels in spans on the server.
- **Impact:** 🟠 High

### SEC-12 🟡 Insecure defaults in `settings.py`
- **Location:** `config/settings.py:35-42`, `:47-56`.
- **Problem:**
  - `DEBUG = ENVIRONMENT == "dev"`, and `ENVIRONMENT` defaults to `"dev"`, so a missing variable means DEBUG pages in production.
  - A missing `SECRET_KEY` silently becomes a random 32-char lowercase string generated per process with `random` (not `secrets`). Each gunicorn/daphne/celery process signs sessions and password-reset tokens differently, so users get logged out at random and reset links fail.
  - There is no `SECURE_PROXY_SSL_HEADER`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS` or `SECURE_SSL_REDIRECT`, even though nginx terminates TLS.
  - `ALLOWED_HOSTS` contains LAN IPs and possibly `None`, and `CSRF_TRUSTED_ORIGINS` contains `http://192.168.1.81`.
- **Solution:** Fail fast: `SECRET_KEY = os.environ["SECRET_KEY"]` and `DEBUG = os.environ.get("DEBUG") == "1"`. Add the `SECURE_*` settings for production. Build `ALLOWED_HOSTS` from a comma-separated environment variable. Run `python manage.py check --deploy` in CI.
- **Impact:** 🟡 Medium

### SEC-13 🟡 No brute-force protection, and the README's CAPTCHA claim isn't true
- **Location:** `apps/user_app/api_views.py:90-134` (API login), `apps/user_app/views.py:168` (web login), registration, password reset. `django-ratelimit` and `django-recaptcha` are installed but neither is used anywhere outside tests.
- **Problem:** Unlimited password guessing on both login endpoints, plus unlimited account creation and reset emails (Mailtrap or SMTP cost, spam).
- **Solution:** Set DRF `DEFAULT_THROTTLE_CLASSES` / rates (e.g. `ScopedRateThrottle` with `login: 5/min`). Add `@ratelimit` or reCAPTCHA (`ReCaptchaField`) to the web login, register and reset forms.
- **Impact:** 🟡 Medium

### SEC-14 🟡 Open redirect after web login
- **Location:** `apps/user_app/views.py:196-197` (`redirect(request.GET.get('next', …))`).
- **Problem:** `https://goodbites.online/login?next=https://evil.example` sends a freshly authenticated admin to an attacker's page, which makes phishing much more convincing.
- **Solution:** Check the target with `url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure())`, or use Django's `LoginView`.
- **Impact:** 🟡 Medium

### SEC-15 🟡 Weak password handling and default passwords for seeded accounts
- **Location:** `apps/user_app/serializers.py:89-93` (API registration calls `make_password` without `validate_password`); `apps/common/constants.py:24`, `:34`, `:38` (staging company/automation accounts fall back to `"password"`).
- **Problem:** `AUTH_PASSWORD_VALIDATORS` only run in the Django forms, so the API accepts `"1"` as a password. If a seed command runs without those environment variables, it creates real company accounts with the password `password`.
- **Solution:** Call `django.contrib.auth.password_validation.validate_password` in a `validate_password` method on the serializer. Make the seed commands raise when the variables are missing.
- **Impact:** 🟡 Medium

### SEC-16 🟡 Internal exception text returned to clients
- **Location:** `apps/user_app/api_views.py:206-207` (`{"exception": str(e)}`), `:246-247` (logout returns 500 with `str(e)` for an *invalid* token); similar `str(e)` returns in `apps/user_app/views.py:241`.
- **Problem:** Database errors (constraint names, SQL fragments) reach API clients and end up shown in the app (see the frontend report's SEC-11). A bad refresh token is a client error, but it is reported as a 500.
- **Solution:** Catch specific exceptions (`TokenError` → 400, `IntegrityError` → 400 with a fixed message), log the rest with `logger.exception`, and return a generic message.
- **Impact:** 🟡 Medium

### SEC-17 🟡 The whole settings module is exposed to templates, and the Firebase token is sent to every client
- **Location:** `config/context_processors.py:3` (`return {'MY_SETTING': settings}`); `apps/recipe_app/models.py:7`, `:94-100` (`…?alt=media&token={FIREBASE_TOKEN}` on every recipe image URL).
- **Problem:** Any template can render `{{ MY_SETTING.SECRET_KEY }}` or `{{ MY_SETTING.DATABASES }}`, so a single template mistake leaks secrets. Firebase download tokens are per object: reusing one global token for every image means anyone who learns it can read any object whose path they can guess.
- **Solution:** Expose only the specific values templates need (e.g. `WEBSOCKET_URL`, `ENVIRONMENT`). Serve images through public-read paths or per-object tokens, or generate signed URLs on the server.
- **Impact:** 🟡 Medium

### SEC-18 🔵 API schema and internal code docs are public
- **Location:** `apps/api/urls.py` (`public=True, permission_classes=(AllowAny,)` for Swagger/ReDoc); `apps/common/urls.py` (`/docs/` serves the Sphinx autoapi build without login).
- **Problem:** The complete endpoint map and the docstrings of internal modules (ETL, settings helpers) are handed to anyone scanning the site.
- **Solution:** Require staff login for `/docs/` and the Swagger UI in production, or publish them only in dev.
- **Impact:** 🔵 Low

### SEC-19 🔵 `pickle` used for ETL intermediate data
- **Location:** `apps/etl_app/etl/load/recipe/main.py:120`, `load/recipe/functions.py:127`, `load/ingredient/functions.py:117`, `extract/recipe/pingo_doce/models.py:92`.
- **Problem:** Unpickling runs code from whatever is in the per-task SQLite files. The risk is low while only the worker writes them, but the files are downloadable (SEC-03) and stored in a shared, writable volume.
- **Solution:** Store JSON (the data is plain dicts and lists).
- **Impact:** 🔵 Low

---

## 2. Correctness and bugs

### BUG-01 🟠 User search always returns 500
- **Location:** `apps/user_app/api_views.py:348` (`exclude(user_type=User.UserType.ADMIN.value)`); `:870` has the same code.
- **Problem:** `User` has neither a `user_type` field nor `UserType.ADMIN`, so `GET /api/v1/user/list` raises `AttributeError` on every call.
- **Solution:** `.exclude(type__in=[User.UserType.APP_ADMIN, User.UserType.APP_STAFF]).exclude(is_superuser=True)`.
- **Impact:** 🟠 High

### BUG-02 🟠 Creating a group always fails, and the invite serializer creates groups
- **Location:** `apps/group_app/serializers.py:53` and `:152` (`user.user_type`); `:55` and `:154` (`user.groups.count()` counts *Django auth* groups); `:131-170` (`GroupInviteSerializer.create` is a copy of `GroupSerializer.create` and calls `Group.objects.create`).
- **Problem:** `POST /api/v1/group` raises `AttributeError`. Even after that is fixed, the limit check counts permission groups instead of app groups, and `POST /api/v1/group/invite` creates a new Group instead of a `GroupInvite`.
- **Solution:** Use `user.type`, count `Group.objects.filter(owner=user)` (or the related name of `Group.users`), and write a real invite `create()` that checks the inviter is the group's owner or an admin.
- **Impact:** 🟠 High

### BUG-03 🟠 Recipe reports can't be created through the API
- **Location:** `apps/recipe_app/api_views.py:483` and `:543`: `RecipeReportView` defines `post` twice. The second (an update, by id) replaces the first (create, by `recipe_id`). `:497-499` also catches `User.DoesNotExist` around `Recipe.objects.get`.
- **Problem:** Every report the app submits is handled as an update of report `id=-1`, so a 400 is returned. A missing recipe raises an uncaught `Recipe.DoesNotExist`, which returns a 500.
- **Solution:** Rename the second method to `patch`, and catch `Recipe.DoesNotExist`.
- **Impact:** 🟠 High

### BUG-04 🟠 Views that return `None` turn successful operations into 500s
- **Location:** `apps/user_app/api_views.py:524-543` (`UserView.delete`); `apps/recipe_app/api_views.py:812-830` (`RecipeRatingView.delete`); `apps/common/views.py:243-266` (`total_task_chart_data`).
- **Problem:** DRF and Django require a response object. The account or rating is deleted, but the client gets a 500 and will probably retry or show an error (compare the frontend's BUG-06). `UserView.delete` also creates a `RefreshToken` it never uses, and leaves the user's existing refresh tokens valid until they expire. The dashboard's weekly chart never loads.
- **Solution:** Return `Response(status=204)` / `JsonResponse(data)`. On account deletion, blacklist all of the user's `OutstandingToken`s.
- **Impact:** 🟠 High

### BUG-05 🟠 Marking a notification as seen always fails
- **Location:** `apps/notification_app/api_views.py:47` (`Notification.objects.get(id=id, user=user)`).
- **Problem:** The field is `to_user`, so Django raises `FieldError` and `PATCH /api/v1/notification` returns 500.
- **Solution:** Use `to_user=user`.
- **Impact:** 🟠 High

### BUG-06 🟠 User serialization crashes for users without a birth date
- **Location:** `apps/user_app/models.py:190-194` (`age` reads `self.birth_date.year`); `apps/user_app/serializers.py:39` (`age` field). `get_age` at `:48` is never called because `age` isn't a `SerializerMethodField`.
- **Problem:** `birth_date` is nullable and optional at registration. For such users, `GET /api/v1/auth` (session restore), `GET /api/v1/user` and registration's own response all raise `AttributeError`.
- **Solution:** Make the property return `None` when `birth_date` is missing, or use `age = serializers.SerializerMethodField()` with the existing `get_age`.
- **Impact:** 🟠 High

### BUG-07 🟠 Several web flows crash
- **Location:**
  - `apps/user_app/views.py:239`: `redirect('login', {"msg": …})` reverses `login` with a dict argument → `NoReverseMatch` after every successful web registration.
  - `:755`: `instance.send_invitation_email()` is missing its required argument → `TypeError` on "resend invite".
  - `apps/user_app/forms.py:489-490`: `User.UserType.STAFF` does not exist → `AttributeError`.
- **Problem:** The user is created, but the page errors. Invites can't be resent.
- **Solution:** Use `messages.success(...)` and `redirect('login')`. Make `send_invitation_email(self)` use `self` instead of taking an argument. Replace `STAFF` with `APP_STAFF`.
- **Impact:** 🟠 High

### BUG-08 🟠 Undefined names in the ingredient ETL
- **Location:** `apps/etl_app/etl/load/ingredient/main.py:124-144`, `:233-234` (`IngredientAuditLog`, `create_audit_log`); `load/ingredient/functions.py:159`; `transform/ingredient/continente/functions.py:74`, `:79` (`Ingredient`).
- **Problem:** The first ingredient that needs an audit log raises `NameError`, as does any bulk or packaged size in the transform step, so the task fails part-way.
- **Solution:** Add the missing imports, and run `ruff check --select F821` in CI (TST-02) so this can't ship again.
- **Impact:** 🟠 High

### BUG-09 🟡 Unvalidated query parameters: 500s and unbounded page sizes
- **Location:** About 15 list views, e.g. `apps/user_app/api_views.py:344-345`, `apps/recipe_app/api_views.py:327-328`, `:549`, `:965`; `apps/shopping_app/api_views.py:365-366`.
- **Problem:** `?page=abc` raises `ValueError`, so the client gets a 500. `page_size` is documented as one of `[5, 10, 20, 40]` but never checked: `page_size=1000000` serializes the whole table, with the N+1 queries from PERF-01 on top.
- **Solution:** Use a DRF `PageNumberPagination` subclass with `page_size_query_param` and `max_page_size = 50` (see DUP-01), or parse with a small serializer.
- **Impact:** 🟡 Medium

### BUG-10 🟡 Searching liked recipes by text returns 500
- **Location:** `apps/recipe_app/api_views.py:1162`, `:1165` (`tags__title`).
- **Problem:** The `Tag` field is `text` (`apps/recipe_app/models.py:144`), so any non-numeric search raises `FieldError`.
- **Solution:** Use `tags__text__icontains`.
- **Impact:** 🟡 Medium

### BUG-11 🟡 The recipe list computes `liked` and `saved` for the wrong user
- **Location:** `apps/recipe_app/api_views.py:349-356` (re-assigns `user`), `:412` (`context={'user': user}`).
- **Problem:** With `?created_by=`, `user` becomes the recipe author, so the `liked` / `saved` flags show the author's state instead of the requester's.
- **Solution:** Use a separate variable (`author`), and always pass `request.user` in the context.
- **Impact:** 🟡 Medium

### BUG-12 🟡 Wrong pagination links
- **Location:** `apps/api/serializers.py:230-238` (`next` / `previous` drop `page_size` and every filter); `apps/recipe_app/api_views.py:1302` (saved recipes uses `endpoint_name="api_calendar_list"`); `apps/shopping_app/api_views.py:388` (`"api_user_list"`).
- **Problem:** A client that follows `next` loses its search and page size, and two endpoints link to other resources.
- **Solution:** Build links from `request.get_full_path()` with `page` replaced, which DRF's paginator already does (DUP-01).
- **Impact:** 🟡 Medium

### BUG-13 🟡 Misrouted URLs and a duplicated view
- **Location:** `apps/etl_app/urls.py:39`, `:56` (`…/log/clear` → `download_log`); `:65` (`terms` → `TaskTableView`); `apps/etl_app/views.py:1302`, `:1321` (`download_log` defined twice).
- **Problem:** "Clear log" downloads the log, and `/terms` shows the task table.
- **Solution:** Write a real `clear_log` view (POST plus permission check), remove the stray route, and delete the duplicate function.
- **Impact:** 🟡 Medium

### BUG-14 🟡 Conditions that are always true or always false
- **Location:** `apps/user_app/serializers.py:135` (`and not 'old_password'` is always `False`); `apps/shopping_app/serializers.py:40`, `:93` (`(not user and not group) and (user and group)` is always `False`); `apps/user_app/serializers.py:150`, `:204` (`GoalSerializer` / `FollowRequestSerializer` inherit `UserSerializer`'s validators).
- **Problem:** The intended validation never runs. The password check only works because the view re-checks it.
- **Solution:** `'old_password' not in self.initial_data`, `if not (user or group) or (user and group)`, and inherit from `serializers.ModelSerializer`.
- **Impact:** 🟡 Medium

### BUG-15 🔵 Dashboard statistics are wrong
- **Location:** `apps/common/views.py:83-84` (`created_at__month=…` without a year counts the same month of every year); `:103` (`LOAD` is labelled "Large Tasks").
- **Solution:** Filter on both year and month (or `created_at__gte=first_of_month`), and fix the label.
- **Impact:** 🔵 Low

### BUG-16 🔵 Duplicated and dead fields on `User`
- **Location:** `apps/user_app/models.py:148-188`: `email`, `is_active`, `created_at`, `updated_at`, `objects` and `USERNAME_FIELD` are each declared twice. `security_group` is a second M2M to `Group` that Django's permission system ignores. `is_admin` is never read.
- **Problem:** The later declaration silently wins, which makes it easy to edit the wrong one. `security_group` looks like it grants permissions but doesn't.
- **Solution:** Remove the duplicates and the dead fields in one migration.
- **Impact:** 🔵 Low

### BUG-17 🔵 Late-binding closure in the Continente extractor
- **Location:** `apps/etl_app/etl/extract/recipe/continente/main.py:570` (B023: a lambda/inner function uses the loop variable `card`).
- **Problem:** If the function runs after the loop moves on (e.g. in the thread pool added in `e5bba11`), every call sees the last `card`.
- **Solution:** Bind it explicitly with `lambda card=card: …` or `functools.partial`.
- **Impact:** 🔵 Low

---

## 3. Architecture, concurrency and ETL

### ARC-01 🟠 Lost updates between the web process and the Celery worker
- **Location:** `apps/etl_app/models.py:603-617` (`launch`), `:680-740` (`cancel` / `pause` / `finish` / `fail`), `apps/etl_app/tasks.py:240-243`.
- **Problem:** `launch()` calls `_launch_task.delay()` and then `self.save()` with the `Task` loaded *before* the worker ran. If the worker already set `RUNNING`, the web process writes `WAITING` back over it. The same full-row `save()` from `pause` / `cancel` overwrites `items_processed` / `step` written by the worker, and the worker's next `task.save()` can write `RUNNING` over `PAUSED`.
- **Solution:** Write only the fields you changed (`save(update_fields=[...])`), use `Task.objects.filter(pk=…).update(...)` for status transitions (or `select_for_update()` inside `transaction.atomic()`), and pass `task_id=` to `apply_async` so `celery_task_id` is known *before* the message is sent.
- **Impact:** 🟠 High

### ARC-02 🟠 The zombie reaper can cancel healthy tasks
- **Location:** `apps/etl_app/tasks.py:368-417`; scheduled every 10 minutes in `config/settings.py` (`CELERY_BEAT_SCHEDULE`).
- **Problem:** `inspect().active()` returns `None` or a partial dict when a worker is busy, restarting or slow to reply (its timeout is 1 s). Every `RUNNING` task not in that answer is then cancelled. A task that is between `.delay()` and saving its `celery_task_id` (ARC-01) is cancelled too. Each cancel also triggers ARC-03.
- **Solution:** Skip the run when `active` is `None`. Require a task to be missing from two consecutive inspections, or use a heartbeat field the worker updates (`last_seen_at`) and reap on `last_seen_at < now - 15 min`.
- **Impact:** 🟠 High

### ARC-03 🟠 Cancelling one task kills every scraping task on the worker
- **Location:** `apps/etl_app/tasks.py:422-444` (`pkill`-style `kill -9` of every `firefox.*--headless`); called from `Task.cancel()` (`models.py:687`). Also `finish()` / `fail()` call `__die_gracefully()` → `revoke(terminate=True)` on the task's *own* id from inside the running task (`models.py:727-740`, `:796-811`).
- **Problem:** With `--concurrency=4`, cancelling one task (or a false reap, ARC-02) SIGKILLs the browsers of up to three healthy tasks. A task that revokes itself with `terminate=True` asks the worker to SIGTERM its own pool process; this likely explains crashes and "zombie" tasks seen after successful runs.
- **Solution:** Keep each task's driver handle (or browser PID) and quit only that one, in a `finally:` block. Don't revoke from inside the task: return normally, and only revoke when cancelling from outside.
- **Impact:** 🟠 High

### ARC-04 🟡 Job scheduling has no locking or null checks
- **Location:** `apps/etl_app/tasks.py:37-185` (`_launch_job`), `:191-218` (`_stop_job`), `:240`.
- **Problem:** Reading `current_task` and creating a task are not atomic, so a beat trigger and a force-start that overlap create two tasks for one job. `_stop_job` crashes on a job with no tasks (`current_task.pause()` on `None`). `_launch_task` crashes if the task was deleted while queued.
- **Solution:** Run `_launch_job` inside `transaction.atomic()` with `Job.objects.select_for_update().get(id=…)`, and guard the `None` / `DoesNotExist` cases.
- **Impact:** 🟡 Medium

### ARC-05 🟡 "Force start" runs scheduling inside the HTTP request
- **Location:** `apps/etl_app/models.py:332-333` (`_launch_job(self.id, force_start=True)` called directly, not `.delay()`), triggered from `job_force_start` (`views.py:755`).
- **Problem:** The request blocks on log setup and database work, and with `debug_mode` the whole scrape runs inside the gunicorn worker until it times out.
- **Solution:** `_launch_job.delay(self.id, force_start=True)`.
- **Impact:** 🟡 Medium

### ARC-06 🟡 Blocking I/O and fragile lifecycle in the async consumers and ASGI entrypoint
- **Location:** `config/websocket/consumers.py:90-127`, `:170-203`; `config/asgi.py`.
- **Problem:**
  - Synchronous `open()` / `readline()` run on the event loop, and every client polls once a second.
  - `asyncio.create_task(...)` isn't stored or cancelled, so the loop keeps running after disconnect until the file is closed.
  - `TaskLogConsumer.disconnect` raises `AttributeError` when `connect` closed before setting `task_group_name`.
  - `asgi.py` imports `django.conf.settings` and the routing (which imports models) *before* setting `DJANGO_SETTINGS_MODULE` and calling `get_asgi_application()`. It only works because the environment variable happens to be set elsewhere.
- **Solution:** Push log lines through the channel layer from the logger (a custom `logging.Handler` that calls `group_send`) instead of tailing files, or read with `aiofiles`. Keep the task handle and cancel it in `disconnect`. Follow the Channels ordering: set the environment variable, call `get_asgi_application()`, then import the routing.
- **Impact:** 🟡 Medium

### ARC-07 🟡 Firebase is initialized at import time, and models import settings directly
- **Location:** `apps/common/apps.py:13-16` (module-level `credentials.Certificate(...)` + `initialize_app`); `apps/recipe_app/models.py:7` (`from config.settings import FIREBASE_TOKEN`).
- **Problem:** Every `manage.py` command, test run and CI job crashes if the key file is missing, even ones that never touch Firebase. Importing `config.settings` directly bypasses `override_settings` and Django's settings indirection.
- **Solution:** Initialize lazily in a helper (`get_bucket()` that initializes once), or in `AppConfig.ready()` guarded by a setting. Use `from django.conf import settings`.
- **Impact:** 🟡 Medium

### ARC-08 🟡 Three persistence and serialization stacks
- **Location:** peewee models and SQLite files in 14 ETL modules; `flask_marshmallow` / `marshmallow` in `apps/etl_app/constants.py:3` and `extract/recipe/pingo_doce/models.py:4`; Django ORM and DRF serializers everywhere else.
- **Problem:** Two ORMs, two serializer libraries and a Flask extension inside a Django project. Intermediate data uses a different schema and validation model from production data, and a pickle (SEC-19). Settings even silence `RemovedInMarshmallow4Warning`.
- **Solution:** Move the ETL staging data to Django models (or plain JSON files validated with DRF serializers or pydantic, which is already installed), then remove peewee, marshmallow and Flask.
- **Impact:** 🟡 Medium

### ARC-09 🟡 Hand-written `APIView`s instead of DRF generics
- **Location:** All `apps/*/api_views.py` (~4,500 lines).
- **Problem:** Each endpoint parses `id` from query strings, paginates, checks ownership and formats errors by hand. That is the direct cause of BUG-01, 03, 04, 05, 09, 10, 12 and SEC-07, SEC-09.
- **Solution:** Move to `ModelViewSet`s with `get_queryset()` scoped to `request.user`, a shared paginator, permission classes and a custom exception handler for the error format. Keep the current URLs with explicit routes so the Android app keeps working.
- **Impact:** 🟡 Medium

### ARC-10 🔵 Naive datetimes with `USE_TZ = True`
- **Location:** 12 `datetime.now()` calls (ruff DTZ005), e.g. `apps/common/views.py:83-91`, `:214-246`.
- **Problem:** Queries mix naive and aware values, which emits `RuntimeWarning`s and puts month and week boundaries in the wrong place around DST changes.
- **Solution:** Use `django.utils.timezone.now()` / `localdate()`.
- **Impact:** 🔵 Low

---

## 4. Performance and optimization

### PERF-01 🟠 N+1 queries in recipe lists
- **Location:** `apps/recipe_app/serializers.py:103-135` (`get_liked`, `get_saved`, `get_rated`); `apps/recipe_app/models.py:104-117` (`likes`, `saves`, `rating` properties each run a query); `tags` and `created_by` are nested without prefetching. The codebase contains 2 `select_related` / `prefetch_related` calls in total.
- **Problem:** About 7 queries per recipe, so a page of 40 costs about 280 queries. This hits every feed, search, liked, saved and created list in the app.
- **Solution:** In the list querysets: `.select_related('created_by').prefetch_related('tags').annotate(likes_c=Count('users_liked', distinct=True), saves_c=Count('users_saved', distinct=True), avg_rating=Avg('ratings__rating'), liked=Exists(...user...), saved=Exists(...))`, and have the serializer read the annotations.
- **Impact:** 🟠 High

### PERF-02 🟡 No indexes beyond foreign keys
- **Location:** No `db_index` or `Meta.indexes` in any model. `Recipe.Meta.ordering = ['-views']` (`apps/recipe_app/models.py:122`) applies to every recipe query, and `Task` / `Job` are filtered by `status` and `created_at`.
- **Solution:** Add indexes on `Recipe(views)`, `Recipe(created_at)`, `Task(status)`, `Task(created_at)` and `Notification(to_user, seen)`. Consider a trigram (`pg_trgm`) index for `title__icontains`.
- **Impact:** 🟡 Medium

### PERF-03 🟡 HTTP requests without timeouts in scrapers
- **Location:** 10 `requests.get(...)` calls (ruff S113), e.g. `apps/etl_app/etl/extract/recipe/continente/main.py:112`, `:153`, `:184`; `extract/recipe/pingo_doce/main.py:30`, `:99`, `:120`, `:339`, `:385`; `extract/ingredient/continente/main.py:290`.
- **Problem:** One stalled TCP connection hangs a worker slot forever. With 4 slots and the reaper (ARC-02) relying on `inspect()`, a few hangs stall the whole ETL.
- **Solution:** Use one `requests.Session` with `timeout=(5, 30)` and a `Retry` adapter (backoff on 429/5xx).
- **Impact:** 🟡 Medium

### PERF-04 🟡 The dashboard runs about 35 COUNT queries per page view
- **Location:** `apps/common/views.py:76-124` (about 15 counts), `:201-240` (12 monthly counts), `:243-260` (8 counts).
- **Solution:** Use `Task.objects.values('type').annotate(c=Count('id'))`, plus `TruncMonth('created_at')` grouping for the yearly chart: 3 queries in total.
- **Impact:** 🟡 Medium

### PERF-05 🟡 Production server and image configuration
- **Location:** `docker-compose.prod.yaml` (`gunicorn … -k uvicorn.workers.UvicornWorker -w 1`, `.:/app` bind mount); `DockerFiles/Dockerfile-Django` (default `CMD` is WSGI, so no WebSockets if the compose command is dropped; `playwright install` pulls Chromium, Firefox and WebKit into the *web* image); `DockerFiles/Dockerfile-Celery-Worker` (installs `firefox-esr` *and* Playwright browsers).
- **Problem:** A single worker process serves all HTTP and WebSocket traffic. Images are several GB and include browsers the web server never uses.
- **Solution:** Run `-w $(2*CPU+1)` (the Channels layer is already on Redis). Install browsers only in the worker image and only the one you use. Remove the source bind mount in production.
- **Impact:** 🟡 Medium

### PERF-06 🔵 Logs and SQL dumps are read fully into memory
- **Location:** `apps/etl_app/views.py:790-800`, `:1302-1356` (`HttpResponse(file.read())`); task and job detail views read the entire log into the template.
- **Solution:** Use `FileResponse(open(path, 'rb'), as_attachment=True)`, and show only the last N lines in the detail page.
- **Impact:** 🔵 Low

### PERF-07 🔵 `print()` in production paths and blanket warning suppression
- **Location:** `apps/etl_app/tasks.py:415`, `apps/user_app/serializers.py:196`, `apps/user_app/api_views.py:978`, among others; `config/settings.py:377-379` (ignores all `DeprecationWarning`s).
- **Problem:** Unstructured output to stdout, and upgrade blockers stay hidden (see BLD-01).
- **Solution:** Use the module logger, and remove the global filter (keep a targeted one if it is still needed).
- **Impact:** 🔵 Low

---

## 5. Dead code

### DEAD-01 🟡 Unused apps and duplicate files
- **Location:** `apps/api_old/` (12 files, not in `INSTALLED_APPS`, including the 1,477-line `old_tests_ignore.py`); `apps/api/serializers.py` is byte-for-byte identical to `apps/api_old/serializers.py`; `apps/dispensery_app/` (not installed); the untracked `apps/api/old_tests_ignore.py`; `guidelines.py` (a 60-line import-comment skeleton at the repo root).
- **Problem:** About 2,000 lines that look live, duplicate the real code, and confuse grep and reviews.
- **Solution:** Delete them; git keeps the history. Move any test from the old files that still applies into `apps/api/tests/` (TST-01).
- **Impact:** 🟡 Medium

### DEAD-02 🟡 About 700 lines of unreachable follow and goal API code
- **Location:** `apps/user_app/api_views.py:546-1238` (`FollowView`, `FollowersListView`, `FollowsListView`, `UsersToFollowView`, `FollowRequestListView`, `FollowRequestView`, `IdealWeightView`, `GoalsView`); routes commented out in `apps/api/urls.py:72-85`.
- **Problem:** The code references 22 undefined names (`Follow`, `FollowRequest`, `UserToFollowSerializer`, …), so it cannot run. The Android app still has screens for follows and goals (see the frontend report).
- **Solution:** Either finish the feature (import the models, re-enable the routes, add tests) or delete it and remove the app's dead endpoints.
- **Impact:** 🟡 Medium

### DEAD-03 🔵 Unused classes and functions
- **Location:** `apps/api/decorator.py` (`CsrfExemptSessionAuthentication`), `apps/api/middleware.py` (`DisableCSRFForAPIMiddleware`), `apps/api/views.py` (`CustomPagination`), `apps/api/serializers.py` (`RefreshTokenSerializer`, `ResetSerializer`, `from_refresh_token`), `apps/user_app/serializers.py:104` (`UserProfileSerializer`), `config/celery.py` (`debug_task`), `apps/etl_app/models.py:824` (`kill_orphaned_firefox_instances`), `apps/etl_app/etl/extract/ingredient/continente/functions.py:18` (`separate_unit_title`), `apps/recipe_app/models.py:112` (second `saves` property).
- **Solution:** Delete them. The CSRF-disabling helpers in particular shouldn't be left around to be wired up later.
- **Impact:** 🔵 Low

### DEAD-04 🔵 Lint noise
- **Location:** ruff: 395 unused imports (F401), 51 unused variables (F841), 63 f-strings without placeholders (F541), 38 redefinitions (F811), 13 star imports (F403) causing 268 "may be undefined" warnings (F405).
- **Solution:** Run `ruff check --fix` once and commit it separately, then gate in CI (NOR-06).
- **Impact:** 🔵 Low

### DEAD-05 🔵 Unused or redundant dependencies
- **Location:** `requirements.txt`: `django-rest-authtoken`, `django-smart-selects`, `django-ratelimit` (installed, unused; see SEC-13), `pika` + `PyAMQP` (Celery uses `kombu`/`amqp`), `Flask` / `flask-marshmallow` (only for `Marshmallow()` instances), `bs4` (a meta-package; `beautifulsoup4` is already listed), `google-generativeai` / `google-ai-generativelanguage` (one call with `api_key=""` at `apps/etl_app/etl/transform/recipe/continente/main.py:453`), `peewee` (ARC-08).
- **Solution:** Remove them after ARC-08, and re-freeze from a clean venv.
- **Impact:** 🔵 Low

### DEAD-06 🔵 Committed binaries and stray files
- **Location:** `bin/geckodriver` and `bin/geckodriver-v0.34.0-linux64.tar.gz` (plus the `install_geckodriver` command); `__init__.py` files in `logs/`, `nginx/`, `nginx/ssl-secrets/`, `bin/`; duplicated `TIME_ZONE` / `USE_TZ` in settings (`:203-207`, `:290-291`); `DJANGO_SETTINGS_MODULE` set in both `pytest.ini` and `pyproject.toml`.
- **Solution:** Install geckodriver in the worker Dockerfile (or drop Selenium in favour of Playwright), and remove the stray files.
- **Impact:** 🔵 Low

---

## 6. Code duplication

### DUP-01 🟠 Pagination and list responses copied into about 15 views
- **Location:** Every `*ListView` and list `get` in `apps/*/api_views.py`: `int(request.GET.get('page'))` + `Paginator` + `try/except` + `ListResponseSerializer.build_` / `build__` (two variants of the same builder in `apps/api/serializers.py:214`, `:262`).
- **Problem:** BUG-09 and BUG-12 had to be "fixed" 15 times and never were.
- **Solution:** One `PageNumberPagination` subclass that returns the existing `{_metadata, result}` shape, set as `DEFAULT_PAGINATION_CLASS`. The Android client keeps working unchanged.
- **Impact:** 🟠 High

### DUP-02 🟡 Permission dictionaries rebuilt in every view
- **Location:** `apps/etl_app/views.py` (e.g. `:160-176`, `:282-306`), `apps/user_app/views.py` (`:320-330` and about 10 more), `apps/recipe_app/views.py`: blocks of `"can_x": self.request.user.has_perm("app.can_x")`.
- **Problem:** This is where the wrong `task_app.` label (SEC-05) was copied around.
- **Solution:** Use Django's built-in `{{ perms.etl_app.can_edit_job }}` in templates, which needs no view code at all.
- **Impact:** 🟡 Medium

### DUP-03 🟡 Three nearly identical compose files and Dockerfiles
- **Location:** `docker-compose.yaml`, `docker-compose.dev.yaml` and `docker-compose.prod.yaml` differ by a few lines (TZ env, the command, which Dockerfile the worker uses, the beat scheduler flag). `DockerFiles/Dockerfile` and `Dockerfile-Celery-Worker` differ only by the Playwright install.
- **Problem:** They have already drifted (e.g. the dev beat has no `DatabaseScheduler` flag, and prod workers use the image *without* Playwright).
- **Solution:** One base `compose.yaml` plus `compose.override.yaml` (dev) / `compose.prod.yaml` overrides, and one multi-stage Dockerfile with `web` and `worker` targets.
- **Impact:** 🟡 Medium

### DUP-04 🟡 Duplicated consumers and ETL source modules
- **Location:** `TaskLogConsumer` / `JobLogConsumer` (`config/websocket/consumers.py`, about 70 identical lines); `download_log` ×2 (BUG-13); the per-source `continente` / `pingo_doce` extract/transform modules repeat request, image-download and parsing helpers.
- **Solution:** A `LogStreamConsumer` base class with a `get_log_path()` hook. A shared `etl/common/http.py` (session, retries, image download) used by every source.
- **Impact:** 🟡 Medium

### DUP-05 🔵 Copy-pasted serializer logic
- **Location:** `apps/group_app/serializers.py:131-184` (`GroupInviteSerializer` copied from `GroupSerializer`; this is BUG-02); `apps/shopping_app/serializers.py:30-50` vs `:85-115`.
- **Solution:** Extract a shared `enforce_quota(user, kind)` helper.
- **Impact:** 🔵 Low

---

## 7. Naming and normalization

### NOR-01 🟡 Inconsistent API error format and status codes
- **Location:** `ErrorResponseSerializer.from_dict`, `.from_params` and `.from_serializer_errors` are used interchangeably, and some views return a raw `{"error": …}` (`apps/calendar_app/api_views.py:377`). Not-found returns 400, successful deletes return 200 or 204, and bad tokens return 500.
- **Problem:** The Android app has to special-case each endpoint (see the frontend's DUP-01).
- **Solution:** A DRF `EXCEPTION_HANDLER` that emits one shape, plus `NotFound` → 404, deletes → 204, validation → 400.
- **Impact:** 🟡 Medium

### NOR-02 🟡 Inconsistent endpoint design
- **Location:** `apps/api/urls.py`: `group` vs `groups`, `shopping/shopping-list/list`, `recipe/create` (lists created recipes), `recipe/background`. Ids are passed as query parameters (`?id=`) instead of path segments, and a POST is used for updates (BUG-03).
- **Solution:** For a `/api/v2/`, use REST resources (`/recipes/{id}/`, `/recipes/{id}/like/`, `/groups/{id}/invites/`). Keep v1 frozen until the app migrates.
- **Impact:** 🟡 Medium

### NOR-03 🔵 Misspellings, including some in public names
- **Location:** `dispensery_app`, `_transform_ingridients`, `CalenderAppConfig`, `ideial_weigh_lower_limit` / `ideial_weigh_upper_limit` (API field names), `fmc_token` (it is an FCM token), `DEFAULT_FROM_EMAIL = 'no-replay@goodbites.online'` (users see this), "Webscoket" and "sensetive" in the env templates.
- **Solution:** Fix the internal names now. Change API field names in v2 only, or accept both spellings for a release.
- **Impact:** 🔵 Low

### NOR-04 🔵 Model field conventions
- **Location:** `User.type` and `Issue.type` shadow the builtin; `follows_c` / `followers_c`; `height` / `weight` / `user_portion` use `-1` as "unknown" instead of `NULL`; `birth_date` is a `DateTimeField`.
- **Solution:** Use `user_type`, `follows_count`, nullable fields and a `DateField`, in a planned migration together with the API v2.
- **Impact:** 🔵 Low

### NOR-05 🔵 Docstrings and labels that contradict the code
- **Location:** `apps/etl_app/views.py:698-750` (`job_disable` is documented as "Resume", `job_enable` as "Pause", and both claim permission checks that don't exist); `apps/etl_app/models.py:318-319` (`can_enable_job` → "Can pause Job"); "Create a new recipe" docstrings on group and shopping endpoints; `UserListView`'s parameter is named `string`, while its Swagger text says it searches "first name, last name", fields that don't exist.
- **Solution:** Fix them while touching each view. Wrong docstrings are how SEC-03 went unnoticed.
- **Impact:** 🔵 Low

### NOR-06 🟡 No linter, formatter or pre-commit hook
- **Location:** `pyproject.toml` only configures pytest.
- **Problem:** ruff finds 919 issues, including 36 undefined names (BUG-08, DEAD-02) that any CI lint would have caught.
- **Solution:** Add `[tool.ruff]` with `select = ["E", "F", "B", "S", "DTZ", "DJ"]`, `ruff format`, and a `pre-commit` config, and run them in CI.
- **Impact:** 🟡 Medium

---

## 8. Build, deployment and dependencies

### BLD-01 🟠 End-of-life and unpatched dependencies
- **Location:** `requirements.txt`: `Django==5.0` (the 5.0 series ended support in April 2025, and `5.0` is the initial release without any of the 5.0.x security fixes), `gunicorn==21.2.0` (request-smuggling fixes landed in 22.x/23.x), `djangorestframework==3.15.1`, `Werkzeug==3.0.3`, `urllib3==2.2.2`, `requests==2.32.3`, `cryptography==42.0.8`. Compose: `redis:5.0` and `postgres:13` (both end-of-life), `rabbitmq:3-management`, `nginx:latest` (unpinned).
- **Problem:** Known, published vulnerabilities in the web framework and the WSGI server of an internet-facing app.
- **Solution:** Upgrade to Django 5.2 LTS, then the latest DRF, SimpleJWT and gunicorn. Run `pip-audit` in CI. Pin image tags (`postgres:17`, `redis:7`, `rabbitmq:4-management`, `nginx:1.27`) and enable Dependabot.
- **Impact:** 🟠 High

### BLD-02 🟡 Containers run as root and the image may contain secrets
- **Location:** `DockerFiles/*` (no `USER`); `DockerFiles/entrypoint.sh` chowns to `appuser:appgroup`, which is never created, and is never used as an `ENTRYPOINT`; there is no `.dockerignore`, and `Dockerfile-Django` runs `COPY . /app/`.
- **Problem:** The image built by `Dockerfile-Django` includes `.env`, `apps/common/secrets/*.json`, `venv/`, `.git/` and `nginx/ssl-secrets/*.key` from the build machine. Anyone who can pull the image gets every secret. Root in the container combined with the source bind mount means a compromised worker can rewrite the source.
- **Solution:** Add a `.dockerignore` (`.env*`, `**/secrets/`, `venv/`, `.git/`, `nginx/ssl-secrets/`, `logs/`). Add a non-root `USER`. Pass secrets as environment variables or Docker secrets at runtime.
- **Impact:** 🟡 Medium

### BLD-03 🟡 A single flat requirements file
- **Location:** `requirements.txt` (about 190 pins from a `pip freeze`, mixing runtime, Sphinx and its themes, pytest, Flask and Playwright).
- **Problem:** Production images ship docs and test tooling, and transitive pins drift without anyone noticing.
- **Solution:** Use `requirements/base.in`, `dev.in` and `docs.in` compiled with `pip-tools` (or `uv`) to hashed lockfiles.
- **Impact:** 🟡 Medium

### BLD-04 🟡 Deployment is manual and has no health checks
- **Location:** The compose files (no `healthcheck`, and `depends_on` without `condition: service_healthy`); migrations, `collectstatic` and `create_groups` are manual README steps; CI's `deploy` job is just `echo`.
- **Problem:** Django and Celery start before Postgres and RabbitMQ are ready and crash-loop. A deploy without `migrate` serves a stale schema.
- **Solution:** Add health checks on Postgres, RabbitMQ and Redis, and a one-shot `migrate` service that the app services depend on (or have an entrypoint run `migrate --check`).
- **Impact:** 🟡 Medium

### BLD-05 🔵 Environment templates and TLS script
- **Location:** `.env.dev.docker` and `.env.dev.full_local` are tracked (placeholders only, which is fine). Older history used `DB_*` names, but the code now reads `POSTGRES_*`. `generate_ssl_secrets.sh` uses `sudo` and generates a self-signed `CN=localhost` certificate into the path the production nginx mounts.
- **Solution:** Keep one `.env.example` that lists every variable the code reads (including `JWT_SIGNING_KEY`, `FIREBASE_TOKEN`, `WEBSOCKET_URL`, the seed passwords). Document Let's Encrypt for production.
- **Impact:** 🔵 Low

### BLD-06 🔵 File logging inside the source tree without rotation
- **Location:** `config/settings.py` `LOGGING` (`logs/info.log`, `logs/error.log` via `FileHandler`); per-task logs under `apps/etl_app/logs`.
- **Problem:** The files grow forever on the bind-mounted source directory, and logging setup fails if the directory doesn't exist.
- **Solution:** In containers, log to stdout and let Docker or your log driver handle retention. Otherwise use `RotatingFileHandler`, and purge old task logs together with old tasks.
- **Impact:** 🔵 Low

---

## 9. Testing, CI and documentation

### TST-01 🟠 The REST API has no tests
- **Location:** `apps/*/tests*`: 130 collected tests. Almost all check that dashboard pages render (`test_page_renders_correctly_authed` / `_not_authed`), and 2 live-scraper tests hit continente.pt. The 1,478-line API test file was deleted (`apps/api/old_tests.py`) and survives only as `*_ignore` copies. `apps/calendar_app`, `group_app`, `shopping_app` and `notification_app` have empty `tests.py` files.
- **Problem:** No test covers anything the Android app calls. Every API bug in section 2 (BUG-01 to BUG-06, BUG-10) would have been caught by a single request test.
- **Solution:** Use `APIClient` tests per endpoint: a happy path, unauthenticated → 401, another user's object → 404 (which would also cover SEC-07, SEC-09), and invalid parameters → 400. Start with auth, user, recipe list and recipe detail.
- **Impact:** 🟠 High

### TST-02 🟠 CI cannot pass
- **Location:** `.github/workflows/ci.yml`.
- **Problem:**
  - There is no Postgres service, and the settings default to host `postgres`. Running locally, all 122 database tests error with "could not translate host name 'postgres'".
  - CI uses Python 3.11, while the Docker images use 3.12.
  - `pytest --alluredir` needs `allure-pytest`, which isn't installed, so pytest exits with a usage error.
  - `actions/upload-artifact@v3` was retired by GitHub in January 2025, so the job fails at that step anyway.
  - Firebase initializes at import time (ARC-07) without the key file.
  - `deploy` is an `echo`.
- **Solution:** Add `services: postgres:` with health checks and `POSTGRES_HOST=localhost`. Use Python 3.12. Drop Allure (or install it). Use `upload-artifact@v4`. Mock Firebase in tests. Add `ruff check`, `python manage.py check --deploy`, `makemigrations --check` and `pip-audit` steps. Mark live-scraper tests with `@pytest.mark.network` and skip them in CI.
- **Impact:** 🟠 High

### TST-03 🟡 Unit tests hit live third-party sites
- **Location:** `apps/etl_app/etl/extract/test_extract.py` (`TaskExtractRecipesContinenteTestCase`).
- **Problem:** The tests are slow and flaky, they fail whenever the site changes its markup or rate-limits, and they send real traffic to a retailer from CI.
- **Solution:** Save HTML fixtures and test the parsers against them; keep one opt-in smoke test.
- **Impact:** 🟡 Medium

### TST-04 ⚪ README overstates what is implemented
- **Location:** `README.md`.
- **Problem:** It advertises reCAPTCHA (not used; SEC-13), "HTTPS support" (no secure-cookie or HSTS settings; SEC-12) and integrated testing (CI broken; TST-02). There is no list of required environment variables and no description of the permission model or groups.
- **Solution:** Document the environment variables (BLD-05), the `create_groups` / seed commands and which user types can use the dashboard, and how to run the tests locally (`docker compose up postgres` + `pytest`).
- **Impact:** ⚪ Info

---

## Suggested remediation order

| Phase | Items | Goal |
|---|---|---|
| **1. Hotfix (same day)** | SEC-01, SEC-02, SEC-03, SEC-04, SEC-10, SEC-11 | Revoke leaked credentials, stop token forgery, close the exposed ports, and lock the dashboard and WebSockets to staff |
| **2. Stabilize (1 sprint)** | SEC-05 to SEC-09, SEC-12, BLD-01, BUG-01 to BUG-08, ARC-02, ARC-03, TST-02 | Correct permissions, no PII leaks, working API endpoints, a patched Django, a green CI |
| **3. Refactor (2-3 sprints)** | ARC-01, ARC-04 to ARC-09, PERF-01 to PERF-05, DUP-01, NOR-01, TST-01, TST-03 | DRF generics with a shared paginator and error handler, safe task state transitions, no N+1, API tests |
| **4. Hygiene (ongoing)** | DEAD-*, NOR-02 to NOR-06, DUP-02 to DUP-05, BLD-02 to BLD-06, SEC-13 to SEC-19, BUG-09 to BUG-17, TST-04 | ruff and pre-commit in CI, one compose/Dockerfile setup, lockfiles, API v2 naming |

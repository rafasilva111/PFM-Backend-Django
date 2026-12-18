# PFM-Backend: Code Audit Report (open items)

| | |
|---|---|
| **Project** | ProjectFoodManager / GoodBites backend (Django 5.2, DRF, Celery, Channels) |
| **Branch / commit** | `master` @ `0a261cc` ("update"), plus the uncommitted remediation changes in the working tree |
| **Original audit** | 2026-12-17: 80 findings across security, correctness, architecture, performance, dead code, duplication, naming, build and testing |
| **Re-checked** | 2026-12-18: every finding was checked against the code; the 68 that are fixed were removed from this report |

> Paths are relative to the repository root. Line numbers refer to the working tree on 2026-12-18.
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

12 of the original 80 findings are still open. **Partial** means part of the finding was fixed and the rest is described below.

| ID | Impact | Status | Title |
|---|---|---|---|
| SEC-02 | 🔴 | Open (skipped on request) | Firebase service-account private key in git history |
| BUG-08 | 🟠 | Partial | The ingredient load step can't run |
| TST-01 | 🟠 | Partial | API test coverage is thin, and 46 old dashboard tests fail |
| BLD-01 | 🟡 | Partial | Postgres 13 is end-of-life |
| ARC-08 | 🟡 | Partial | peewee and marshmallow are still used in the ETL |
| ARC-09 | 🟡 | Partial | Hand-written `APIView`s instead of DRF generics |
| DUP-04 | 🟡 | Partial | ETL source modules still repeat image-download and parsing code |
| NOR-02 | 🟡 | Open (deferred to API v2) | Inconsistent endpoint design |
| TST-03 | 🟡 | Partial | Scraper tests have no offline fixtures |
| DEAD-05 | 🔵 | Partial | peewee, marshmallow and the deprecated `google-generativeai` are still dependencies |
| NOR-03 | 🔵 | Partial | Misspelled public API field names |
| NOR-04 | 🔵 | Open (deferred to API v2) | Model field conventions |

Fixed and removed: SEC-01, SEC-03 to SEC-19; BUG-01 to BUG-07, BUG-09 to BUG-17; ARC-01 to ARC-07, ARC-10; PERF-01 to PERF-07; DEAD-01 to DEAD-04, DEAD-06; DUP-01 to DUP-03, DUP-05; NOR-01, NOR-05, NOR-06; BLD-02 to BLD-06; TST-02, TST-04.

---

## 1. Security and privacy

### SEC-02 🔴 Firebase service-account private key in git history
- **Location:** `apps/common/keys/projetofoodmanager-firebase.json` (a `"type": "service_account"` JSON with `private_key_id` / `private_key`), added in `c06dae6` (2024-05-31) and deleted in `16e668a` (2024-07-20). `apps/common/keys/firebase.py` (Firebase web config) was tracked until `74c3be6`. `.env` and `.env.dev` were committed in `3779f72` and removed in `256f65f`.
- **Problem:** The repository is public, so the service-account key is still downloadable from history. A service-account key grants admin access to the Firebase project (Storage, Firestore, Auth, FCM) and bypasses all security rules. The current code loads a *different* key file (`apps/common/secrets/project-food-manager-firebase.json`, correctly ignored), which suggests the project moved. If the old `projetofoodmanager` project is still alive, the key may still work.
- **Solution:** In Google Cloud IAM, delete the leaked key (and every key on that service account), then check the audit logs for use since 2024-05-31. If the old project is unused, delete it. Rewrite history with `git filter-repo --path apps/common/keys --invert-paths` and force-push. Treat any value from the old `.env` files that is still in use as compromised.
- **Impact:** 🔴 Critical
- **state:** Skip this one

---

## 2. Correctness and bugs

### BUG-08 🟠 The ingredient load step can't run (partial)
- **Fixed:** The missing `Ingredient` import in `transform/ingredient/continente/functions.py`.
- **Still open:**
  - `apps/etl_app/etl/load/ingredient/main.py` (`:123-143`, `:232-233`) and `load/ingredient/functions.py:159` use `IngredientAuditLog` and `create_audit_log`, which don't exist anywhere in the codebase.
  - The same module reads and writes `Ingredient.created_by`, `.name` and `.verified`; the `Ingredient` model (`apps/ingredient_app/models.py`) has none of these fields.
  - `load/ingredient/functions.py` is a copy of the recipe loader (it imports recipe models and builds recipes).
  - The `ingredient_app` models also have an unmigrated change (removal of `is_valid` and `link`), so `makemigrations --check` in CI fails until it is resolved.
  - ruff ignores F821 in `apps/etl_app/etl/load/ingredient/` (`pyproject.toml`) so CI can run; remove that ignore when this is finished.
- **Problem:** Any ingredient LOAD task fails with `NameError` or `FieldError` on its first ingredient.
- **Solution:** Decide the ingredient audit model: either add an `IngredientAuditLog` mirroring `RecipeAuditLog` plus the `Ingredient` fields the loader needs (one migration, together with the pending `is_valid`/`link` removal), or rewrite the loader against the existing model. Until then, make `_load_ingredients` fail fast with a clear "not implemented" error.
- **Impact:** 🟠 High

---

## 3. Architecture, concurrency and ETL

### ARC-08 🟡 Three persistence and serialization stacks (partial)
- **Fixed:** Flask / `flask-marshmallow` were removed (plain `marshmallow.Schema` now), pickle was replaced by JSON, and the global warning filters were removed.
- **Still open:** peewee models and per-task SQLite files in 11 ETL modules, and marshmallow schemas in `apps/etl_app/etl/extract/recipe/pingo_doce/models.py` and `transform/recipe/pingo_doce/models.py`; Django ORM and DRF serializers everywhere else.
- **Problem:** Two ORMs and two serializer libraries in one project. The intermediate data uses a different schema and validation model from the production data.
- **Solution:** Move the ETL staging data to Django models (or plain JSON files validated with DRF serializers or pydantic), then remove peewee and marshmallow.
- **Impact:** 🟡 Medium

### ARC-09 🟡 Hand-written `APIView`s instead of DRF generics (partial)
- **Fixed:** All API views now share one paginator (`apps/api/pagination.py`), one exception handler that emits the `{"errors": …}` shape (`apps/api/exceptions.py`), and querysets scoped to the requesting user.
- **Still open:** Every endpoint in `apps/*/api_views.py` is still a hand-written `APIView` that parses `?id=` from the query string and does its own ownership checks.
- **Problem:** Each new endpoint has to repeat the same lookup and permission logic, which is how SEC-07 and SEC-09 happened.
- **Solution:** Move to `ModelViewSet`s with `get_queryset()` scoped to `request.user` and per-resource permission classes. Keep the current URLs with explicit routes so the Android app keeps working; a natural point is the API v2 work (NOR-02).
- **Impact:** 🟡 Medium

---

## 5. Dead code

### DEAD-05 🔵 Remaining redundant dependencies (partial)
- **Fixed:** `django-rest-authtoken`, `django-smart-selects`, `pika`, `PyAMQP`, `Flask`, `flask-marshmallow` and `bs4` were dropped in the new `requirements/*.in` files; `django-ratelimit` is now used.
- **Still open:** `peewee` and `marshmallow` (ARC-08). `google-generativeai` is used by the AI transform step (`transform/recipe/continente/main.py`, key now read from `GEMINI_API_KEY`), but the package is deprecated upstream and warns on import.
- **Solution:** Remove peewee and marshmallow after ARC-08. Move the AI step to the maintained `google-genai` SDK, or drop it if it isn't used.
- **Impact:** 🔵 Low

---

## 6. Code duplication

### DUP-04 🟡 Duplicated ETL source modules (partial)
- **Fixed:** The WebSocket consumers share a `LogStreamConsumer` base class, `download_log` exists once, and every scraper uses the shared HTTP client `apps/etl_app/etl/common/http.py` (session, timeouts, retries).
- **Still open:** Image download + Firebase upload and HTML parsing helpers are still repeated across `extract/recipe/continente/main.py`, `extract/recipe/pingo_doce/main.py` and `extract/ingredient/continente/main.py`, and the four peewee `Recipe` staging models are near-copies.
- **Solution:** Add an `download_and_store_image(url, destination)` helper to `etl/common/`, and share the staging models (or drop them with ARC-08).
- **Impact:** 🟡 Medium

---

## 7. Naming and normalization

### NOR-02 🟡 Inconsistent endpoint design (deferred to API v2)
- **Location:** `apps/api/urls.py`: `group` vs `groups`, `shopping/shopping-list/list`, `recipe/create` (lists created recipes), `recipe/background`. Ids are passed as query parameters (`?id=`) instead of path segments.
- **Why deferred:** Changing v1 routes breaks the Android app.
- **Solution:** For a `/api/v2/`, use REST resources (`/recipes/{id}/`, `/recipes/{id}/like/`, `/groups/{id}/invites/`). Keep v1 frozen until the app migrates.
- **Impact:** 🟡 Medium

### NOR-03 🔵 Misspelled public API field names (partial)
- **Fixed:** All internal misspellings (`dispensery_app` removed, `_transform_ingredients`, `CalendarAppConfig`, `no-reply@` sender, the env templates).
- **Still open:** `ideial_weigh_lower_limit` / `ideial_weigh_upper_limit` (`apps/user_app/serializers.py:157-165`) and `fmc_token` (an FCM token) are API field names the Android app uses.
- **Solution:** Rename in API v2 only, or accept both spellings for one release.
- **Impact:** 🔵 Low

### NOR-04 🔵 Model field conventions (deferred to API v2)
- **Location:** `User.type` and `Issue.type` shadow the builtin; `follows_c` / `followers_c`; `height` / `weight` / `user_portion` use `-1` as "unknown" instead of `NULL`; `birth_date` is a `DateTimeField`.
- **Why deferred:** These names and the `-1` convention are part of the v1 API contract.
- **Solution:** Use `user_type`, `follows_count`, nullable fields and a `DateField`, in a planned migration together with the API v2.
- **Impact:** 🔵 Low

---

## 8. Build, deployment and dependencies

### BLD-01 🟡 Postgres 13 is end-of-life (partial)
- **Fixed:** Django 5.2 LTS, current DRF / SimpleJWT / gunicorn / requests / urllib3 / cryptography in hashed lockfiles; `pip-audit` in CI; Dependabot; pinned `redis:7.4-alpine`, `rabbitmq:4.1-management`, `nginx:1.27-alpine`.
- **Still open:** `docker-compose.yaml` pins `postgres:13.22-bookworm`. Postgres 13 left community support in November 2025. It was kept so the existing data volume still starts; a major-version change needs a dump and restore.
- **Solution:** Follow the upgrade steps in the README (`pg_dumpall`, switch to `postgres:17` on a new volume, restore), then update the image tag. CI already tests against Postgres 17.
- **Impact:** 🟡 Medium

---

## 9. Testing, CI and documentation

### TST-01 🟠 API test coverage is thin, and old dashboard tests fail (partial)
- **Fixed:** `apps/api/tests/test_api.py` (19 tests: auth, user privacy, pagination limits, recipe visibility and ownership, docs access) and `apps/etl_app/tests/test_tasks.py` (10 tests: reaper, task state transitions). All pass.
- **Still open:**
  - `apps/calendar_app`, `group_app`, `shopping_app` and `notification_app` still have empty `tests.py` files; follow, goals, comments, ratings and reports have no API tests.
  - 46 existing dashboard tests fail. They also failed at `0a261cc`, from broken fixtures: missing `super_user` / `staff_user` attributes in `apps/etl_app/tests/test_etl_app_views.py`, `Permission.DoesNotExist`, wrong permission names (e.g. `RecipeTableViewTest.permission = "can_view_recipe_reports"`), and expectations that `Normal` users hold dashboard permissions.
  - CI runs the whole suite, so it stays red until these are fixed or marked `xfail`.
- **Solution:** Fix the shared fixtures in `apps/common/tests/` first (most failures share them), then add `APIClient` tests per endpoint for the remaining apps: a happy path, unauthenticated → 401, another user's object → 404, invalid parameters → 400.
- **Impact:** 🟠 High

### TST-03 🟡 Scraper tests have no offline fixtures (partial)
- **Fixed:** `apps/etl_app/etl/extract/test_extract.py` is marked `network` and deselected by default (`pytest.ini`), so CI no longer hits continente.pt.
- **Still open:** The parsers have no offline tests at all; the only coverage is the opt-in live scrape.
- **Solution:** Save HTML fixtures of a listing and a detail page per source and test the parsing functions against them; keep the live test as an opt-in smoke test (`pytest -m network`).
- **Impact:** 🟡 Medium

---

## Suggested order

| Phase | Items | Goal |
|---|---|---|
| **1. Now** | SEC-02 (when you choose to), TST-01 fixtures, BUG-08 decision + `ingredient_app` migration | A green CI, and no leaked key |
| **2. Next sprint** | BLD-01 Postgres upgrade, TST-01 API tests, TST-03 | Supported database, tests for every endpoint |
| **3. With API v2** | ARC-09, NOR-02, NOR-03, NOR-04 | Clean resource URLs and field names without breaking the Android app |
| **4. ETL refactor** | ARC-08, DUP-04, DEAD-05 | One persistence stack for the ETL |

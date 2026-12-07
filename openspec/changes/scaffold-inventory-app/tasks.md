# Tasks

> Tasks marked **[operator]** are run by the project owner: git initialisation, commits, branch management, installs, and any command that executes code or touches AWS. The implementer writes files only. "Verify" steps in unmarked tasks are also run by the operator. All work happens on the `develop` branch.

## 1. Repository setup

- [ ] 1.1 [operator] Run `git init`, create and switch to the `develop` branch; verify `git branch --show-current` prints `develop`
- [x] 1.2 Write `.gitignore` (Python, `.env`, `.data/`, Terraform state and `.terraform/`, `*.tfvars` except `*.tfvars.example`, IDE files) and create the top-level folders `app/`, `deploy/`, `infra/`, `docs/`; verify with `git status` that `.env` and `*.tfstate` are ignored
- [x] 1.3 Write `app/requirements.txt` (Django, psycopg[binary], gunicorn, whitenoise, django-prometheus) and `app/requirements-dev.txt` (pytest, pytest-django, ruff); verify `pip install -r app/requirements-dev.txt` succeeds in a fresh virtualenv
- [x] 1.4 Write the Django project `ims` and app `inventory` under `app/`; verify `python manage.py check` passes

## 2. Configuration and operability

- [x] 2.1 Implement env-driven `settings.py` per the contract in design.md (fail-closed `DJANGO_DEBUG`, required secret key and DB vars, `DJANGO_SECURE_COOKIES`, `DJANGO_CSRF_TRUSTED_ORIGINS`, whitenoise, stdout logging); add a test that startup fails when `DJANGO_SECRET_KEY` is missing and debug is off
- [x] 2.2 Write `app/.env.example` listing every contract variable with safe local values; verify the app starts locally using only that file
- [x] 2.3 Implement `/healthz` (DB `SELECT 1`, 200/503, no auth); add tests for the healthy and DB-down cases
- [x] 2.4 Wire up django-prometheus and expose `/metrics`; add a test asserting the response contains `django_http_responses_total_by_status`
- [x] 2.5 Add request logging middleware writing method, path, status and duration to stdout; add a test that captures the log output

## 3. Inventory domain

- [x] 3.1 Write the `Category`, `Supplier`, `Product` and `StockMovement` models and initial migration; verify `python manage.py makemigrations --check` reports no changes
- [x] 3.2 Implement the stock movement service (transaction + `select_for_update`, no negative stock); add tests for receive, consume, adjust and the over-consumption rejection
- [x] 3.3 Build login-protected CRUD views and templates for categories, suppliers and products (quantity read-only, protected deletes); add view tests for duplicate SKU, deleting a supplier that is in use, and anonymous redirect
- [x] 3.4 Build the record-movement form, the per-product movement history and the low-stock view; add tests covering the at/below/above reorder-level cases
- [x] 3.5 Register models in the admin (staff only); add a test that a non-staff user is denied
- [x] 3.6 Add a `seed_demo_data` management command creating sample categories, suppliers and products; verify it runs twice without errors (idempotent)

## 4. Local developer workflow

- [x] 4.1 Write the pytest configuration (`pytest.ini`, PostgreSQL test DB from env) and `ruff.toml`; verify `ruff check app` and `pytest` both pass against a local PostgreSQL
- [x] 4.2 Write `docs/architecture.md` with the system diagram and the cross-change contract table, and `app/README.md` with local run and test instructions; verify the README steps work from a clean clone
- [ ] 4.3 [operator] Commit the change to `develop` and push once the remote exists (change 4 creates it); verify `git log` shows the commit on `develop`

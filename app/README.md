# Crafty Yarn IMS: application

Django 5.2 LTS + PostgreSQL inventory app. See [../docs/architecture.md](../docs/architecture.md)
for the overall system and the environment-variable contract.

## Prerequisites

- Python 3.12 (the version the container image uses; 3.13 also works)
- A PostgreSQL 16 server. The quickest way is Docker:

```bash
docker run -d --name ims-postgres \
  -e POSTGRES_DB=ims -e POSTGRES_USER=ims -e POSTGRES_PASSWORD=ims-local-password \
  -p 5432:5432 postgres:16-alpine
```

## Set up

All commands run from the `app/` directory.

```bash
python -m venv .venv
source .venv/bin/activate          # Linux/macOS
# Windows Git Bash:   source .venv/Scripts/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env               # local values; the file is git-ignored
```

Settings read `app/.env` automatically (real environment variables take precedence).
Set `DJANGO_ENV_FILE` to use a different file.

## Run

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo_data      # optional, safe to run repeatedly
python manage.py runserver 8000
```

Open http://localhost:8000/ and log in. Useful URLs:

| URL | What |
|---|---|
| `/products/` | Product catalogue |
| `/products/low-stock/` | Products at or below their reorder level |
| `/categories/`, `/suppliers/` | Reference data |
| `/admin/` | Django admin (staff only; stock movements are read-only there) |
| `/healthz` | Health check (no login) |
| `/metrics` | Prometheus metrics (no login; blocked publicly by nginx in production) |

## Test and lint

```bash
ruff check .
python manage.py makemigrations --check --dry-run
pytest
```

The tests need the PostgreSQL server above; pytest-django creates and drops a
`test_ims` database. The CI pipeline runs the same commands (change 4).

## Notes

- Quantity on hand is never edited directly: record a **stock movement** (receive,
  sell/consume, or a signed adjustment) from a product's page.
- Migrations run only through `python manage.py migrate`, never at web-server start.
  Keep them backward-compatible with the previous release (see the migration policy in
  the architecture doc).

# Proposal: Scaffold the Crafty Yarn inventory app

## Why

Crafty Yarn needs a small information management system to track its yarn stock, and the wider project (containers, Terraform, pipeline, monitoring) needs a real workload to build, ship and observe. This change creates that workload and fixes the operational contract (health, metrics, configuration) that every later change depends on.

## What Changes

- Initialise the repository (git, `.gitignore`, top-level layout: `app/`, `deploy/`, `infra/`, `.github/`, `docs/`).
- Create a Django project backed by PostgreSQL with an `inventory` app:
  - Categories, suppliers and yarn products (SKU, fibre, weight, colour, quantity on hand, reorder level).
  - Stock movements (receive, sell/consume, adjust) that are the only way quantity changes.
  - Low-stock view listing products at or below their reorder level.
  - Login-protected web UI plus the Django admin.
- Add operability endpoints: `/healthz` (liveness + database check) and `/metrics` (Prometheus format).
- All runtime configuration comes from environment variables; logs go to stdout.
- Automated tests (pytest) and linting (ruff) runnable locally against PostgreSQL.

## Capabilities

### New Capabilities
- `inventory-management`: Managing yarn products, categories, suppliers and stock movements, including low-stock reporting and access control.
- `app-operability`: The app's operational contract: health endpoint, metrics endpoint, environment-based configuration, stdout logging and the migration command.

### Modified Capabilities
- None (greenfield project).

## Impact

- New code under `app/` (Django project, `inventory` app, tests, `requirements.txt`).
- New dependencies: Django, psycopg, gunicorn, whitenoise, django-prometheus, pytest-django, ruff.
- Establishes the contract consumed by `containerise-app`, `provision-ec2-infrastructure`, `add-deployment-pipeline` and `add-monitoring-alerting` (see design.md - Cross-change contract).

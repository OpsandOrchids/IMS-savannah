# Design: Scaffold the Crafty Yarn inventory app

## Context

Greenfield repository. This app is the workload for a DevOps demonstration: it will run in containers on a single t3.small EC2 instance (2 GB RAM) over plain HTTP, be deployed by GitHub Actions through SSM, and be monitored by Prometheus. Those later changes depend on choices made here, so this document also holds the **cross-change contract**.

## Goals / Non-Goals

**Goals:**
- A small but realistic Django app with real data rules (stock only moves through movements, no negative stock).
- An operational surface (`/healthz`, `/metrics`, env config, stdout logs) that the container, pipeline and monitoring changes can rely on without revisiting the app.
- Tests runnable locally and in CI against real PostgreSQL.

**Non-Goals:**
- REST API, SPA frontend, multi-tenant or multi-warehouse support.
- Purchase orders, invoicing, barcode scanning.
- Polished UI design: server-rendered templates with minimal styling are enough.

## Decisions

### D1. Repository layout
```
app/                Django project (ims/), inventory app, tests, requirements.txt, Dockerfile (change 2)
deploy/             Everything shipped to the host (change 2, 4, 5)
infra/              Terraform + cloud-init (change 3)
.github/workflows/  Pipeline (change 4)
docs/               Runbook, architecture, accepted risks
```
A single repository keeps app, runtime, infrastructure and pipeline versioned together, so one commit SHA describes the whole system.

### D2. Data model
`Category`, `Supplier`, `Product` (FK to both, `PROTECT` on delete), `StockMovement` (FK to product and user, `type` in receive/consume/adjust, signed effect). Quantity on hand is stored on `Product` and updated inside the same transaction that writes the movement, with `select_for_update()` on the product row to avoid lost updates. *Alternative:* compute quantity as a sum of movements on read. Rejected: slower list and low-stock queries and more complex, for no benefit at this scale.

### D3. Static files with whitenoise
The app serves its own static files through whitenoise. *Alternative:* nginx serves a shared static volume. Rejected: it couples the proxy to the app image and needs a volume populated on every deploy.

### D4. Health check depth
`/healthz` runs `SELECT 1` with a short connect timeout. It answers "can this app serve requests?", which is what the deploy health gate and the blackbox probe need. It bypasses authentication and session middleware.

### D5. Metrics via django-prometheus
It gives request, latency and DB metrics with no custom code. `/metrics` is served by the app on its internal port; **the reverse proxy must not expose it publicly** (enforced in change 2).

### D6. Settings from environment
One `settings.py` reads the environment (no per-environment settings modules). `DJANGO_DEBUG` defaults to false, so a missing variable fails closed.

### Cross-change contract

| Item | Value | Consumed by |
|---|---|---|
| App port | `8000` (gunicorn), published on host loopback `127.0.0.1:8000` only | change 2 (host nginx upstream), change 5 (scrape on the compose network) |
| Web server | nginx installed on the host (not containerised), config shipped in the bundle | changes 2, 3, 4 |
| Branching | all work on `develop`; `main` is the only branch that builds, scans and deploys | change 4 |
| Health | `GET /healthz`, 200 / 503 | change 2 (container healthcheck), change 4 (deploy gate), change 5 (probe) |
| Metrics | `GET /metrics` on `:8000`, internal only | change 5 |
| Migrate | `python manage.py migrate --noinput` | change 4 (`deploy.sh`) |
| Image | `ghcr.io/<owner>/ims:<git-sha>` | changes 2, 4 |
| Env vars | `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_SECURE_COOKIES`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `GUNICORN_WORKERS` | change 2 (`.env.example`), change 4 (rendered from SSM) |
| Secrets source (prod) | SSM Parameter Store `/ims/prod/*` | changes 3, 4, 5 |

## Risks / Trade-offs

- [Plain HTTP means session cookies are not `Secure`] → Controlled by `DJANGO_SECURE_COOKIES`, so turning TLS on later is a config change. Recorded as an accepted risk.
- [Migrations only roll forward] → The backward-compatible migration requirement (expand, then contract) keeps automatic rollback of the app image safe.
- [Quantity stored redundantly] → Movement history is the audit trail; a management command can recompute and verify quantities if needed.

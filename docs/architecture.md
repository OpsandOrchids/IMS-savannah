# Crafty Yarn IMS: Architecture

A small Django + PostgreSQL inventory system for Crafty Yarn. It runs in containers on a
single AWS EC2 instance behind host-installed nginx, is provisioned by Terraform and
cloud-init, deployed by a 4-stage GitHub Actions pipeline through SSM, and monitored by
Prometheus, Grafana and Alertmanager with email alerts through Amazon SES.

## System overview

```
 GitHub (develop: test only | main: test -> build & push -> trivy scan -> deploy)
    |                                   |                                |
    |                              ghcr.io/<owner>/ims:<sha>      OIDC -> AWS role
    |                              (+ scanned-<sha> on pass)      bundle -> S3 releases/<sha>/
    |                                   |                         ssm send-command
    v                                   v                                |
 +--------------------------------- EC2 t3.small (Ubuntu 24.04) ---------v-----------+
 |  SG: 80 public | 22 admin /32 only                                                |
 |                                                                                   |
 |  nginx (host, :80) --> 127.0.0.1:8000 --> [app: gunicorn/Django] --> [db: pg16]   |
 |     blocks /metrics                         |  /healthz  /metrics      |          |
 |                                             v                          v          |
 |  [prometheus] [grafana 127.0.0.1:3000] [alertmanager] [exporters]   /data (EBS)   |
 |        |                                    |                                     |
 |        +------------------------------------+--> SES SMTP :587 --> alert email    |
 +-----------------------------------------------------------------------------------+
   Secrets: SSM Parameter Store /ims/prod/*, rendered on the host at deploy time.
```

## Repository layout

| Path | Contents | Change |
|---|---|---|
| `app/` | Django project `ims`, app `inventory`, tests, requirements, Dockerfile | 1, 2 |
| `deploy/` | Deployment bundle: compose file, nginx site config, deploy script, monitoring config | 2, 4, 5 |
| `infra/` | Terraform (state bootstrap + main stack) and cloud-init | 3, 5 |
| `.github/workflows/` | The pipeline | 4 |
| `scripts/` | SSM deploy sender called by the pipeline's deploy job | 4 |
| `docs/` | Architecture, runbook, deployment and monitoring guides | all |
| `openspec/` | Specs, designs and task lists for each change | all |

## Application

- **Domain:** categories, suppliers, yarn products (unique SKU, fibre, weight, colour,
  price, reorder level) and stock movements (receive, consume, adjust).
- **Invariant:** quantity on hand changes only through a stock movement, recorded in the
  same transaction under a row lock, and can never go negative. The admin shows
  movements read-only for the same reason.
- **Low-stock report:** products at or below their reorder level, largest shortfall first.
- **Access:** every inventory page requires login; the admin requires staff status.

## Cross-change contract

| Item | Value | Consumed by |
|---|---|---|
| App port | `8000` (gunicorn), published on host loopback `127.0.0.1:8000` only | change 2 (host nginx upstream), change 5 (scrape on the compose network) |
| Web server | nginx installed on the host (not containerised); site config shipped in the bundle | changes 2, 3, 4 |
| Health | `GET /healthz`: 200 `{"status": "ok"}` or 503 `{"status": "error"}`; no auth; any Host header | change 2 (container healthcheck), change 4 (deploy gate), change 5 (blackbox probe) |
| Metrics | `GET /metrics` on `:8000`, Prometheus format; internal only (nginx returns 404 publicly) | change 5 |
| Migrate | `python manage.py migrate --noinput` (never run automatically at web start) | change 4 (`deploy.sh`) |
| Image | `ghcr.io/<owner>/ims:<git-sha>` | changes 2, 4 |
| Branching | all work on `develop`; `main` is the only branch that builds, scans and deploys | change 4 |
| Secrets source (prod) | SSM Parameter Store `/ims/prod/*` | changes 3, 4, 5 |

### Environment variables

| Variable | Required when `DJANGO_DEBUG=false` | Default in debug | Notes |
|---|---|---|---|
| `DJANGO_SECRET_KEY` | yes | insecure local key | |
| `DJANGO_DEBUG` | no | `false` | Fails closed |
| `DJANGO_ALLOWED_HOSTS` | yes | `localhost,127.0.0.1` | Comma-separated; production: the Elastic IP, `localhost`, `127.0.0.1` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | no | empty | Comma-separated, with scheme, e.g. `http://<eip>` |
| `DJANGO_SECURE_COOKIES` | no | `true` outside debug | `false` for the plain-HTTP deployment |
| `DJANGO_LOG_LEVEL` | no | `INFO` | |
| `DJANGO_TIME_ZONE` | no | `UTC` | |
| `POSTGRES_HOST` | yes | `localhost` | `db` inside compose |
| `POSTGRES_PORT` | no | `5432` | |
| `POSTGRES_DB` | yes | `ims` | |
| `POSTGRES_USER` | yes | `ims` | |
| `POSTGRES_PASSWORD` | yes | `ims` | |
| `GUNICORN_WORKERS` | no | `2` | Read by `app/gunicorn.conf.py` in the container |

`/healthz` and `/metrics` are answered by middleware ahead of host validation, so the
deploy gate (`127.0.0.1`), the blackbox probe (`host.docker.internal`) and Prometheus
(`app:8000`) don't need to be in `DJANGO_ALLOWED_HOSTS`.

## Migration policy

Migrations must stay compatible with the previous release's code (expand, then contract):
automatic rollback redeploys the previous image against the already-migrated schema. To
remove a field, stop using it in one release and drop the column in a later one.

## Accepted risks

| Risk | Why accepted | Production fix |
|---|---|---|
| No TLS: plain HTTP on the Elastic IP | No domain for this demonstration | certbot on host nginx with a domain or an sslip.io hostname; set `DJANGO_SECURE_COOKIES=true` |
| Single instance, single AZ | Cost and scope | Multi-AZ behind a load balancer, managed database |
| Monitoring runs on the instance it monitors | Cost and scope | External uptime probe, or a CloudWatch `StatusCheckFailed` alarm to SNS |
| Migrations roll forward only | Standard for Django | Expand/contract policy above |

# Design: Containerise the app and define the compose stack

## Context

The target host is a t3.small (2 vCPU burstable, 2 GB RAM, plus a 2 GB swap file from change 3) running app, database and the change 5 monitoring stack together. A project requirement is that **the instance has an installed web server**, so nginx runs on the host (installed by cloud-init in change 3) rather than as a container. There is no TLS (accepted risk), so nginx listens on port 80 only. The app contract is in `scaffold-inventory-app/design.md`.

## Goals / Non-Goals

**Goals:**
- A small, reproducible, non-root image.
- One compose file that serves both local development and production, selected by env vars.
- Host nginx as the single public entry point, with its site config versioned in the bundle.
- A memory budget that keeps the whole system, monitoring included, inside 2 GB.
- `deploy/` as the deployment bundle contract for change 4.

**Non-Goals:**
- Orchestrators (ECS, Kubernetes, Swarm), multiple replicas, zero-downtime deploys.
- TLS termination (host nginx makes a later certbot setup straightforward; out of scope now).
- Database backups beyond EBS snapshots (change 3).
- Running nginx locally: local development talks to the app on `localhost:8000` directly.

## Decisions

### D1. Multi-stage Dockerfile on `python:3.12-slim`
A builder stage builds wheels; the runtime stage installs only those wheels, runs `collectstatic`, creates an unprivileged `app` user, and sets a `HEALTHCHECK` on `/healthz`. `CMD` runs gunicorn bound to `0.0.0.0:8000` inside the container with `GUNICORN_WORKERS` (default 2). *Alternatives:* Alpine (musl breaks psycopg wheels and slows builds); distroless (no shell for `manage.py` one-off commands). Slim is a reasonable middle ground, and Trivy in change 4 keeps it honest.

### D2. One compose file, env-selected image
```yaml
app:
  image: ${IMAGE_REGISTRY:-ims}:${IMAGE_TAG:-local}
  build: ../app          # used locally; the host runs `up --no-build`
  ports: ["127.0.0.1:8000:8000"]
```
Locally `docker compose up --build` builds `ims:local`. On the host, `deploy.sh` sets `IMAGE_REGISTRY=ghcr.io/<owner>/ims` and `IMAGE_TAG=<sha>`, then runs `pull` and `up -d --no-build`. *Alternative:* separate `docker-compose.prod.yml` override. Rejected: two files drift.

### D3. Host nginx in front of a loopback-published app
```
 internet :80 --> [nginx on host] --> 127.0.0.1:8000 --> [app container] --ims net--> [db container]
                     |
                     +-- location = /metrics { return 404; }
```
- The app publishes `127.0.0.1:8000:8000`. Binding to loopback matters: Docker writes its own iptables rules for published ports and bypasses host firewalls such as UFW, so `0.0.0.0` would expose 8000 whenever the security group allowed it. The SG is a second layer, not the only one.
- `db` publishes nothing. Monitoring UIs added in change 5 publish `127.0.0.1:<port>` only.
- `deploy/nginx/ims.conf` sets `server_tokens off`, forwarded headers (`X-Forwarded-For`, `X-Forwarded-Proto`, `Host`), `client_max_body_size`, short proxy timeouts, and blocks `/metrics`.
- *Why the bundle owns `ims.conf` (not cloud-init):* changes to the web server config then go through the pipeline, are validated with `nginx -t` before any container changes, and are restored by automatic rollback (change 4). If cloud-init wrote it, every config change would replace the instance (`user_data_replace_on_change`).
- *Alternative considered:* nginx as a container. Replaced to meet the installed-web-server requirement; it also uses less memory.

### D4. Memory budget (t3.small)

| Service | Limit | Change |
|---|---|---|
| db (postgres:16-alpine) | 384 MB | 2 |
| app (gunicorn, 2 workers) | 384 MB | 2 |
| prometheus | 256 MB | 5 |
| grafana | 192 MB | 5 |
| cadvisor | 128 MB | 5 |
| alertmanager | 64 MB | 5 |
| node-exporter | 48 MB | 5 |
| postgres-exporter | 48 MB | 5 |
| blackbox-exporter | 32 MB | 5 |
| **Container total** | **1536 MB** | |
| host nginx (not a container) | about 10 MB | 3 |

That leaves about 400 MB for the OS, Docker, nginx and the SSM agent; swap absorbs spikes. PostgreSQL is tuned to match (`shared_buffers=96MB`, `max_connections=30`). All services use `restart: unless-stopped`.

### D5. Data persistence via host bind mount
`db` mounts `${DATA_DIR}/postgres:/var/lib/postgresql/data`. On the host `DATA_DIR=/data`, where change 3 mounts the dedicated EBS volume. Locally `DATA_DIR` defaults to `./.data` (git-ignored). *Alternative:* named Docker volume. Rejected for production because it lives under `/var/lib/docker` on the root volume and would not survive instance replacement.

### D6. Bundle layout (contract with change 4)
```
deploy/
  docker-compose.yml
  .env.example          # documentation only; the real .env is rendered on the host
  nginx/ims.conf        # installed to /etc/nginx/sites-available/ims.conf by deploy.sh
  deploy.sh             # added by change 4
  prometheus/ alertmanager/ grafana/ blackbox/   # added by change 5
```
Every bind-mounted config path in compose is relative to `deploy/`, so the bundle works from any extraction directory (`/opt/ims/releases/<sha>/`). The compose project name is pinned to `ims`.

## Risks / Trade-offs

- [Single compose host, so a deploy restarts the app with seconds of downtime; nginx returns 502 meanwhile] → Accepted for a single-instance demo; the automatic rollback in change 4 limits how long a bad release stays down.
- [The `/metrics` block is only enforced where host nginx runs, not locally] → The test stage validates `ims.conf` with `nginx -t`; the change 4 verification checks that `/metrics` returns 404 on the instance.
- [The memory budget is tight; a load spike can push into swap] → Low `vm.swappiness` (change 3), plus the change 5 alerts on low memory and swap usage.
- [`postgres:16-alpine` upgrades across major versions need a dump and restore] → Pin the major version; a major upgrade is a separate planned change.
- [Bind mount path must exist with correct ownership] → cloud-init (change 3) creates `/data/postgres`; the postgres image fixes ownership on first init.

# Tasks

> Tasks marked **[operator]** are run by the project owner. The implementer writes files only. "Verify" steps in unmarked tasks are also run by the operator. All work happens on the `develop` branch.

## 1. App image

- [x] 1.1 Write `app/.dockerignore` excluding `.env`, `.git`, test caches and local data; verify the `docker build` context stays small (check the build output)
- [x] 1.2 Write the multi-stage `app/Dockerfile` (wheels builder, slim runtime, `collectstatic`, non-root `app` user, `HEALTHCHECK` on `/healthz`, gunicorn `CMD` with `GUNICORN_WORKERS`); verify `docker build -t ims:local app/` succeeds and `docker run --rm ims:local id -u` prints a non-zero UID
- [ ] 1.3 [operator] Verify the image holds no secrets: `docker history --no-trunc ims:local` and a filesystem listing show no `.env` or secret values; note the image size for `docs/architecture.md`

## 2. Compose stack

- [x] 2.1 Write `deploy/docker-compose.yml` with `app` and `db` on an internal `ims` network: pinned project name `ims`, `IMAGE_REGISTRY`/`IMAGE_TAG` image selection with a local `build:` fallback, app published on `127.0.0.1:8000` only, health checks, `depends_on: condition: service_healthy` for the database, `restart: unless-stopped`, memory limits from the design.md budget; verify `docker compose config` renders without warnings
- [x] 2.2 Configure `db` with the `${DATA_DIR}/postgres` bind mount and the tuning flags (`shared_buffers`, `max_connections`); verify data survives `docker compose down && docker compose up -d`
- [x] 2.3 Write `deploy/.env.example` covering the full env contract plus `IMAGE_REGISTRY`, `IMAGE_TAG`, `DATA_DIR`; verify a fresh `cp .env.example .env && docker compose up --build` brings the stack up healthy and `curl localhost:8000/healthz` returns 200

## 3. Host web server configuration

- [x] 3.1 Write `deploy/nginx/ims.conf` (listen 80, `server_tokens off`, proxy to `127.0.0.1:8000` with forwarded headers, `location = /metrics { return 404; }`, body size limit, proxy timeouts); verify it passes `docker run --rm -v "$PWD/deploy/nginx/ims.conf:/etc/nginx/conf.d/default.conf:ro" nginx:stable nginx -t`. The upstream may be unreachable in that container, but the syntax check must pass.

## 4. Verification and docs

- [ ] 4.1 [operator] Verify the container surface locally: `docker compose ps` shows only `127.0.0.1:8000` published, and nothing listens on 5432 from the host
- [ ] 4.2 [operator] Verify memory limits are applied: `docker stats --no-stream` shows each service's limit matching the budget
- [x] 4.3 Write `deploy/README.md` documenting the local workflow, the bundle layout contract, the host-nginx topology and the memory budget; verify a walkthrough from a clean clone works as written
- [ ] 4.4 [operator] Commit to `develop`

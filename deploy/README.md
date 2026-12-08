# Crafty Yarn IMS: deployment bundle

This directory is the **deployment bundle**: everything the EC2 host needs to run a
release, except secrets. The pipeline (change 4) uploads it to S3 as
`releases/<sha>/` and the host extracts it to `/opt/ims/releases/<sha>/`.

## Topology

```
 internet :80 --> [nginx on the host] --> 127.0.0.1:8000 --> [app container] --ims net--> [db container]
                      |                                        gunicorn/Django       postgres:16-alpine
                      +-- /metrics --> 404                                           /data/postgres (EBS)
```

- **nginx is installed on the host** (cloud-init, change 3), not containerised. It is
  the only public listener (port 80). Its site config is [nginx/ims.conf](nginx/ims.conf).
- **The app publishes `127.0.0.1:8000` only.** Docker's port rules bypass host
  firewalls, so a `0.0.0.0` binding would expose the app directly.
- **The database publishes no port.** Only containers on the `ims` network reach it.
- Monitoring services (change 5) join the same stack and publish loopback ports only.

## Bundle layout (contract with change 4)

```
deploy/
  docker-compose.yml   # app + db (+ monitoring from change 5)
  .env.example         # documentation; the real .env is rendered on the host from SSM
  nginx/ims.conf       # -> /etc/nginx/sites-available/ims.conf, checked with nginx -t
  deploy.sh            # added by change 4
  prometheus/ alertmanager/ grafana/ blackbox/   # added by change 5
```

- All paths in `docker-compose.yml` are relative to this directory, so a release runs
  from any extraction directory.
- The compose project name is pinned to `ims`, so every release manages the same
  containers.
- Production selects the image with environment variables, not by editing the file:
  `IMAGE_REGISTRY=ghcr.io/<owner>/ims`, `IMAGE_TAG=<full git sha>`, `DATA_DIR=/data`,
  followed by `docker compose pull && docker compose up -d --no-build`.
- Migrations never run at container start. `deploy.sh` runs
  `docker compose run --rm app python manage.py migrate --noinput` before starting
  the new release.

## Memory budget (t3.small: 2 GB RAM + 2 GB swap)

| Service | Limit | Change |
|---|---|---|
| db (postgres:16-alpine, `shared_buffers=96MB`, `max_connections=30`) | 384 MB | 2 |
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

That leaves about 400 MB for the OS, Docker, nginx and the SSM agent. Every service has
an explicit `mem_limit`: a runaway container is killed and restarted on its own.
If you raise `GUNICORN_WORKERS`, raise the app's limit by about 100 MB per worker and
take that memory from another service.

## Local workflow

Requires Docker with Compose v2. You don't need nginx locally: talk to the app on
port 8000 directly. Run everything from this `deploy/` directory.

```bash
cp .env.example .env                 # local values; deploy/.env is git-ignored
docker compose config --quiet        # validates the file and the variables
docker compose up --build -d         # builds ims:local and starts db, then app
docker compose ps                    # both services should become "healthy"

docker compose exec app python manage.py migrate
docker compose exec app python manage.py createsuperuser
docker compose exec app python manage.py seed_demo_data   # optional, idempotent

curl -i http://localhost:8000/healthz   # 200 {"status": "ok"}
```

Then browse to http://localhost:8000/. The local stack runs as production does:
debug off, static files served by whitenoise.

Database files are in `deploy/.data/postgres` (git-ignored), so they survive
`docker compose down`. To start again with an empty database:

```bash
docker compose down
rm -rf .data
```

### Checks

| What | Command | Expected |
|---|---|---|
| Non-root image | `docker run --rm ims:local id -u` | `10001` |
| No secrets in the image | `docker history --no-trunc ims:local`; `docker run --rm ims:local ls -la /app` | no `.env`, no secret values |
| Only loopback published | `docker compose ps` | app `127.0.0.1:8000->8000/tcp`; db shows no host port |
| Memory limits | `docker stats --no-stream` | `384MiB` limit on app and db |
| nginx config | see below | `syntax is ok`, `test is successful` |

Check the nginx config without installing nginx (from the repository root):

```bash
docker run --rm -v "$PWD/deploy/nginx/ims.conf:/etc/nginx/conf.d/default.conf:ro" nginx:stable nginx -t
```

In Git Bash on Windows, prefix the command with `MSYS_NO_PATHCONV=1` so the volume path
is not rewritten.

### Troubleshooting

- **`required variable ... is missing a value`**: `deploy/.env` is missing or
  incomplete. Copy `.env.example` again.
- **app stays `starting` or `unhealthy`**: check `docker compose logs app`.
  `/healthz` returns 503 while the database is unreachable.
- **db fails with a permissions or ownership error on Windows**: some Docker Desktop
  setups cannot run PostgreSQL on a bind mount from a Windows drive. Running the stack
  from a clone inside WSL2 avoids this. The production host (Linux) is not affected.

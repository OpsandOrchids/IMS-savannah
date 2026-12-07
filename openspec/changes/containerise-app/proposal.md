# Proposal: Containerise the app and define the compose stack

## Why

The app must run identically on a laptop, in CI and on the EC2 host, and the host must be able to run its workload (app, database, later monitoring) from one versioned definition that the pipeline can ship. This change produces that image, that definition, and the web server configuration that fronts it.

## What Changes

- A multi-stage `app/Dockerfile` producing a small, non-root, health-checked runtime image.
- `deploy/docker-compose.yml` with `app` and `db` (PostgreSQL), each with a memory limit sized for a t3.small. The app publishes port 8000 on the host's **loopback interface only**.
- **nginx runs on the host, not in a container** (a project requirement: the instance must have an installed web server). It is the only public entry point on port 80, proxies to `127.0.0.1:8000`, and blocks `/metrics`.
- `deploy/nginx/ims.conf`: the nginx site configuration, shipped in the bundle so web server changes go through the pipeline. Change 3 installs nginx; change 4's deploy script installs, validates and reloads this file.
- PostgreSQL data stored on a host bind path (`/data/postgres`) that change 3 backs with a dedicated EBS volume.
- The **`deploy/` directory becomes the deployment bundle**: everything the host needs except secrets, versioned with the code.
- An env contract (`deploy/.env.example`) and a local workflow (`docker compose up --build`, app at `localhost:8000`).

## Capabilities

### New Capabilities
- `container-runtime`: How the system is packaged and run: the app image, the compose stack, the host web server in front of it, service isolation and resource limits, data persistence, and the deployment bundle layout.

### Modified Capabilities
- None.

## Impact

- New: `app/Dockerfile`, `app/.dockerignore`, `deploy/docker-compose.yml`, `deploy/nginx/ims.conf`, `deploy/.env.example`, `deploy/README.md`.
- Depends on the `app-operability` contract (port 8000, `/healthz`, `/metrics`, env vars).
- Consumed by change 3 (installs nginx, creates host directories, `/data` mount), change 4 (bundle = `deploy/`, `IMAGE_TAG`, nginx config install) and change 5 (adds monitoring services to this compose file within the memory budget set here).

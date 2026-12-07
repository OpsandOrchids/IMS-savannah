# Spec Delta

## Purpose

Defines how the system is packaged and run: the app image, the container stack on a single host, the host web server in front of it, resource limits, data persistence, and the deployment bundle that carries it all to the host.

## ADDED Requirements

### Requirement: Non-root app image
The app image SHALL run gunicorn as a non-root user, contain no build toolchain or dev dependencies, and contain no secrets or `.env` files.

#### Scenario: Process user
- **WHEN** the app container is running
- **THEN** the gunicorn process runs as a non-root UID

#### Scenario: No secrets baked in
- **WHEN** the image filesystem and history are inspected
- **THEN** no `.env` file, secret key or password is present

### Requirement: Image identified by commit
Every image built for deployment SHALL be tagged with the full git commit SHA it was built from, and the compose stack SHALL select the app image through the `IMAGE_TAG` variable.

#### Scenario: Deploy a specific commit
- **WHEN** the stack is started with `IMAGE_TAG=<sha>`
- **THEN** the app container runs the image built from commit `<sha>`

### Requirement: Container health checks
The app and database containers SHALL define health checks, and the app SHALL NOT start until the database is healthy.

#### Scenario: Stack start
- **WHEN** the stack starts
- **THEN** the app container starts after the database reports healthy, and reports healthy itself once `/healthz` returns 200

### Requirement: Host web server is the only public entry point
nginx installed on the host SHALL be the only service listening on a public interface, on port 80, and SHALL reverse-proxy requests to the app on `127.0.0.1:8000`.

#### Scenario: Public request
- **WHEN** a client requests `http://<host>/`
- **THEN** host nginx serves the response from the app container

#### Scenario: App restarting
- **WHEN** the app container is down and a client requests a page
- **THEN** nginx responds with 502 and keeps running

### Requirement: Containers publish only on loopback
Containers SHALL NOT publish ports on public interfaces. The app SHALL publish port 8000 on `127.0.0.1` only; the database SHALL publish no host port.

#### Scenario: App port from outside
- **WHEN** a client outside the host connects to port 8000
- **THEN** the connection fails, while `curl http://127.0.0.1:8000/healthz` on the host succeeds

#### Scenario: Database port
- **WHEN** a client outside the host connects to port 5432
- **THEN** the connection fails because no host port is published

### Requirement: Metrics not publicly exposed
Host nginx SHALL NOT serve `/metrics` to public clients.

#### Scenario: Public request for metrics
- **WHEN** a client requests `http://<host>/metrics`
- **THEN** nginx responds 404 without contacting the app

### Requirement: Web server config shipped with the release
The nginx site configuration SHALL be part of the deployment bundle and versioned with the code, not maintained by hand on the host.

#### Scenario: Config change
- **WHEN** `deploy/nginx/ims.conf` changes in a commit that is deployed
- **THEN** the host serves traffic using the new configuration without manual edits

### Requirement: Admin UIs bound to loopback
Any admin or monitoring UI added to the stack SHALL publish its port on `127.0.0.1` only.

#### Scenario: Grafana port
- **WHEN** a client outside the host connects to the monitoring UI's port
- **THEN** the connection fails, while a connection from the host itself succeeds

### Requirement: Memory limits
Every container in the stack SHALL have an explicit memory limit, and the sum of all limits SHALL leave at least 300 MB for the host OS, nginx and agents on a 2 GB instance.

#### Scenario: Runaway service
- **WHEN** one service exceeds its memory limit
- **THEN** only that container is killed and restarted; the database keeps running

### Requirement: Persistent database storage
Database files SHALL live on the host path `/data/postgres`, so they survive container recreation and instance replacement.

#### Scenario: Recreate the stack
- **WHEN** all containers are removed and the stack is started again
- **THEN** all previously stored inventory data is present

### Requirement: Self-contained deployment bundle
The `deploy/` directory SHALL contain every file the host needs to run the release, including the nginx site configuration, except secrets. Secrets SHALL be supplied only through a `.env` file and secret files created on the host.

#### Scenario: Run from the bundle
- **WHEN** a host with Docker and nginx has only the `deploy/` directory, a `.env` file and registry access
- **THEN** the complete release can be started and served on port 80

### Requirement: Local parity
A developer SHALL be able to build and run the container stack locally with `docker compose up --build`, using `.env.example` values, without installing nginx.

#### Scenario: Local start
- **WHEN** a developer copies `.env.example` to `.env` and runs `docker compose up --build` in `deploy/`
- **THEN** the app is reachable at `http://localhost:8000/` and `/healthz` returns 200

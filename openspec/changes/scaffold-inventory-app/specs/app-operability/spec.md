# Spec Delta

## Purpose

Defines the operational contract the app offers to its runtime, deployment pipeline and monitoring: how it is configured, how its health and metrics are read, and how its schema is migrated.

## ADDED Requirements

### Requirement: Health endpoint
The app SHALL serve `GET /healthz` without authentication, returning HTTP 200 with `{"status": "ok"}` when it can query the database, and HTTP 503 with `{"status": "error"}` otherwise.

#### Scenario: Healthy app
- **WHEN** the database is reachable and `/healthz` is requested
- **THEN** the response is 200 with body `{"status": "ok"}`

#### Scenario: Database unavailable
- **WHEN** the database is unreachable and `/healthz` is requested
- **THEN** the response is 503 with body `{"status": "error"}` within 5 seconds

### Requirement: Metrics endpoint
The app SHALL serve Prometheus-format metrics at `GET /metrics`, including request counts by status code, request latency and database query counts.

#### Scenario: Metrics scraped
- **WHEN** a client requests `/metrics` on the app port
- **THEN** the response is Prometheus text format containing HTTP response counts labelled by status

### Requirement: Environment-based configuration
The app SHALL read all environment-specific settings from environment variables and SHALL refuse to start in non-debug mode when the secret key or database settings are missing.

#### Scenario: Missing secret key
- **WHEN** the app starts with `DJANGO_DEBUG` false and no `DJANGO_SECRET_KEY`
- **THEN** startup fails with an error naming the missing variable

#### Scenario: Plain-HTTP deployment
- **WHEN** `DJANGO_SECURE_COOKIES` is false and `DJANGO_CSRF_TRUSTED_ORIGINS` contains `http://<host>`
- **THEN** login and form submission work over plain HTTP from that origin

### Requirement: Stdout logging
The app SHALL write application and request logs to stdout and SHALL NOT write log files inside the container.

#### Scenario: Request logged
- **WHEN** a request is served
- **THEN** a log line with method, path, status and duration is written to stdout

### Requirement: Separate migration command
The app SHALL apply database migrations only through an explicit migrate command, never automatically at web-server start.

#### Scenario: Web start with pending migrations
- **WHEN** the web server starts and migrations are pending
- **THEN** no migration is applied and the pending migrations are applied only when the migrate command runs

### Requirement: Backward-compatible migrations
Each release's migrations SHALL be compatible with the previous release's code, so the previous release can run against the migrated schema.

#### Scenario: Column removal
- **WHEN** a field is removed from a model
- **THEN** the code stops using it in one release and the column is dropped in a later release

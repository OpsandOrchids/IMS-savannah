# Spec Delta

## Purpose

Defines what happens on the host when a release is deployed: how secrets reach the stack, how releases are laid out, and how a release is migrated, health-gated and automatically rolled back.

## ADDED Requirements

### Requirement: Secrets rendered on the host
The deploy SHALL build the stack's `.env` and secret files on the instance from `/ims/prod/*` parameters using the instance role. Rendered files SHALL be readable only by root, and secret values SHALL NOT appear in deploy output.

#### Scenario: Deploy output inspected
- **WHEN** the SSM command output and S3 log of a deploy are read
- **THEN** no secret value appears in them

#### Scenario: Missing parameter
- **WHEN** a required parameter is missing from Parameter Store
- **THEN** the deploy fails before stopping any running container and names the missing parameter

### Requirement: Per-release directories
Each deploy SHALL extract its bundle into `/opt/ims/releases/<sha>/` and SHALL point the `/opt/ims/current` symlink at a release only after that release passes its health check.

#### Scenario: Successful deploy
- **WHEN** release `<sha>` passes its health check
- **THEN** `/opt/ims/current` resolves to `/opt/ims/releases/<sha>`

#### Scenario: Removed config file
- **WHEN** a file is deleted from `deploy/` in a new release
- **THEN** it is absent from that release's directory

### Requirement: Web server config validated before changes
The deploy SHALL install the release's nginx site configuration on the host and validate it with `nginx -t` before pulling images or changing containers. If validation fails it SHALL restore the previous site configuration and abort.

#### Scenario: Invalid nginx config
- **WHEN** the release's `ims.conf` fails `nginx -t`
- **THEN** the previous site configuration is restored, nginx keeps serving the running release, no container is changed, and the deploy exits non-zero

#### Scenario: Valid nginx config
- **WHEN** the release's `ims.conf` passes `nginx -t`
- **THEN** nginx is reloaded with it after the new containers start

### Requirement: Migrate before start
The deploy SHALL apply database migrations using the new release's image before starting the new app containers, and SHALL abort without changing running containers if migration fails.

#### Scenario: Migration error
- **WHEN** the migrate command fails
- **THEN** the previous release keeps running and the deploy exits non-zero

### Requirement: Health-gated release
After starting the new release and reloading nginx, the deploy SHALL check `/healthz` through host nginx on port 80, retrying for up to 60 seconds, and SHALL treat the release as failed if it never returns 200.

#### Scenario: Healthy release
- **WHEN** `/healthz` returns 200 within 60 seconds
- **THEN** the deploy succeeds

### Requirement: Automatic rollback
If the health check fails and a previous release exists, the deploy SHALL redeploy the previous release, including its nginx site configuration, verify its health, and exit non-zero regardless of the rollback outcome.

#### Scenario: Bad release with previous release
- **WHEN** release `<new>` fails its health check and `/opt/ims/current` points to `<old>`
- **THEN** `<old>`'s containers and nginx configuration are restored, `/healthz` returns 200, `current` still points to `<old>`, and the deploy reports failure

#### Scenario: First deploy fails
- **WHEN** the very first release fails its health check
- **THEN** the deploy exits non-zero and reports that no previous release exists to roll back to

### Requirement: Release pruning
After a successful deploy, the host SHALL keep the 5 most recent release directories and the current one, and delete older ones and unused images.

#### Scenario: Seventh deploy
- **WHEN** a seventh successful deploy completes
- **THEN** only the 5 most recent release directories remain on disk

### Requirement: Idempotent deploy
Deploying the SHA that is already current SHALL succeed and leave the system running that release.

#### Scenario: Redeploy current
- **WHEN** the current SHA is deployed again
- **THEN** the deploy succeeds and the same release keeps serving

# Proposal: Add the 4-stage deployment pipeline

## Why

Deployments must be automatic, gated and repeatable: no image reaches production without passing tests and a vulnerability scan, no long-lived AWS keys live in CI, and a bad release recovers by itself. This change connects the app (change 1), runtime (change 2) and environment (change 3) into a delivery pipeline.

## What Changes

- A branching model in which all work happens on `develop` and `main` is the only branch that ships:
  - push to `develop`, or a PR to `main`: **test stage only**
  - push to `main` (the merge): all four stages
  - the `production` environment accepts deployments from `main` only
- A GitHub Actions workflow with four gated stages:
  1. **test**: lint, Django checks, migration drift check, pytest against a PostgreSQL service container, and validation of the deployment files (compose, deploy script, `nginx -t` on the site config).
  2. **build & push**: build the image and push `ghcr.io/<owner>/ims:<sha>` to the private GHCR package.
  3. **scan**: Trivy scans `<sha>`; on pass the image is also tagged `scanned-<sha>` (and the moving `scanned` tag); on HIGH/CRITICAL findings the pipeline stops.
  4. **deploy**: authenticate with OIDC, upload the `deploy/` bundle to `s3://<bucket>/releases/<sha>/`, run the deploy on the instance through SSM, wait with a deadline, report logs, and fail on non-success.
- `deploy/deploy.sh` (runs on the host): renders `.env` and secret files from Parameter Store, installs and validates the release's nginx site config on the host web server, logs in to GHCR, pulls, migrates, starts, reloads nginx, health-checks, and **automatically redeploys the previous release (containers and nginx config) if the health check fails**.
- Verification after merge only: the pipeline is the only deploy path, so the first deploy, manual rollback and serialisation are verified from `main`. Before merge, the test stage lints and validates the deployment files.
- Per-SHA release folders on the host (`/opt/ims/releases/<sha>/`) with a `current` symlink and pruning.
- Manual rollback: a `workflow_dispatch` input deploys any earlier SHA that was scanned, skipping stages 1-3.
- Deploys serialised by a concurrency group and protected by the GitHub `production` environment.

## Capabilities

### New Capabilities
- `delivery-pipeline`: The CI/CD workflow: stages, gates, image tagging and promotion, CI authentication, bundle delivery, deploy orchestration, reporting and manual rollback.
- `release-deployment`: What happens on the host during a deploy: secret rendering, release layout, migration, health gating, automatic rollback and pruning.

### Modified Capabilities
- None.

## Impact

- New: `.github/workflows/pipeline.yml`, `deploy/deploy.sh`, `docs/deployment.md`.
- GitHub setup (done by the project owner): a repository with `develop` and `main`, a `production` environment restricted to `main` holding the environment variables `AWS_REGION`, `AWS_DEPLOY_ROLE_ARN`, `EC2_INSTANCE_ID`, `ARTIFACT_BUCKET` (from change 3 outputs).
- Relies on change 3's OIDC role, artifacts bucket, instance role and the `/ims/prod/*` parameters (including `ghcr_username`/`ghcr_token`, a classic PAT with `read:packages`).
- Replaces the earlier GitLab-based deploy pattern; see design.md for the improvements carried over.

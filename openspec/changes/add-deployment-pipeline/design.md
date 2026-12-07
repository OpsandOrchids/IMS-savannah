# Design: Add the 4-stage deployment pipeline

## Context

GitHub repository and GitHub Actions; private GHCR package; one EC2 instance managed through SSM, with no inbound access needed for deploys. Change 3 provides the OIDC deploy role, the artifacts bucket, the instance role and the `/ims/prod/*` parameters. Change 2 defines `deploy/` as the bundle. The design builds on an earlier GitLab job by the same author (package to S3, SSM inline bootstrap, poll, print logs) and fixes its weak points.

## Goals / Non-Goals

**Goals:**
- Only tested, scanned images reach production, and the deployed image is exactly the scanned one.
- Secrets never pass through GitHub; AWS access is keyless.
- A failed release recovers automatically; any earlier scanned release can be redeployed on demand.

**Non-Goals:**
- Staging environment, preview environments, blue/green or canary releases.
- Signing images (cosign) and SBOM attestation: noted as future work.
- Automatic database rollback (migrations are forward-only and backward-compatible by policy).

## Decisions

### D1. Branching model and workflow shape
```
 develop  --(push)-->  test
     |
     +--(PR to main)-->  test
     |
     v merge
 main     --(push)-->  test --> build --> scan --> deploy
 main     --(workflow_dispatch: sha)-->               deploy

 on: push(main, develop) | pull_request(main) | workflow_dispatch(sha)
 build/scan: if push && ref == main
 deploy:     if (push && ref == main) || dispatch
             environment: production (deployment branches: main only)
             concurrency: deploy-prod, cancel-in-progress: false
```
- Every job except `test` is gated on `refs/heads/main`. The `production` environment allows only `main`, and the OIDC role trusts only that environment (change 3). Even a workflow edited on `develop` to remove the `if:` gate cannot get AWS credentials.
- *Why `develop` runs only tests:* images are built only from code that is going to ship, so GHCR holds only `main` builds and every `<sha>` tag corresponds to a deployable commit. The trade-off is that Trivy findings surface at merge time rather than on `develop`; the operator can run Trivy locally against a local build before merging to catch them earlier.
- On `workflow_dispatch` the test, build and scan jobs are skipped and deploy runs with `needs` satisfied through `always()` plus an explicit result check. Job permissions are minimal: `contents: read` everywhere, `packages: write` on build and scan, `id-token: write` on deploy only.

### D2. Test stage
`ruff check`, `manage.py check`, `manage.py makemigrations --check --dry-run`, `pytest` with a `postgres:16` service container; for the bundle, `docker compose -f deploy/docker-compose.yml config -q`, `shellcheck deploy/deploy.sh`, and `nginx -t` on `deploy/nginx/ims.conf` inside the official `nginx:stable` image. Change 5 adds `promtool` and `amtool` checks here.

### D3. Promotion by per-SHA tag
Build pushes `:<sha>`. Scan pulls that digest, runs Trivy (`--severity HIGH,CRITICAL --ignore-unfixed --exit-code 1`), and on pass runs `docker buildx imagetools create -t …:scanned-<sha> -t …:scanned …:<sha>`, which retags without rebuilding, so the digest is identical. *Why a per-SHA tag and not just `:scanned`:* a single moving tag only says "the latest scanned image"; rolling back needs proof that an *older* SHA was scanned. The deploy job checks `scanned-<sha>` exists with `docker buildx imagetools inspect`. The host still runs `IMAGE_TAG=<sha>`, so image and bundle share one identifier.

### D4. Deploy stage (runner side)
```
1. checkout <sha>                          (dispatch: the input SHA)
2. verify ghcr ... :scanned-<sha> exists   else fail
3. aws-actions/configure-aws-credentials (OIDC, AWS_DEPLOY_ROLE_ARN)
4. tar -C deploy -czf bundle.tar.gz . ; aws s3 cp -> releases/<sha>/bundle.tar.gz
5. build params.json with jq --arg (no string splicing)
6. aws ssm send-command --document-name AWS-RunShellScript
     --parameters file://params.json --timeout-seconds 900
     --output-s3-bucket-name $ARTIFACT_BUCKET --output-s3-key-prefix ssm-logs/<sha>
7. poll get-command-invocation every 5s, deadline 15 min;
   terminal states: Success | Failed | Cancelled | TimedOut | Cancelling
8. print StandardOutputContent; on non-Success also stderr + s3 log path; exit 1
```
Re-uploading the bundle from a checkout means a rollback never depends on the 30-day S3 lifecycle.

The inline SSM commands are only a bootstrap:
```
set -euo pipefail
D=/opt/ims/releases/<sha>; mkdir -p "$D"
aws s3 cp s3://<bucket>/releases/<sha>/bundle.tar.gz /tmp/bundle-<sha>.tar.gz
tar -xzf /tmp/bundle-<sha>.tar.gz -C "$D"
exec bash "$D/deploy.sh" <sha>
```

### D5. `deploy.sh <sha>` (host side)
```
 SITE=/etc/nginx/sites-available/ims.conf
 1. PREV = readlink /opt/ims/current (may be empty)
 2. fetch /ims/prod/* (get-parameters-by-path --with-decryption)
    -> $D/.env (0600) and $D/secrets/* (0600); fail early if any key missing
    (set +x around this block; values never echoed)
 3. nginx: cp $SITE $SITE.bak ; cp $D/nginx/ims.conf $SITE ; nginx -t
    -> on failure: restore $SITE.bak ; exit 1   (no reload, containers untouched)
 4. docker login ghcr.io with ghcr_username / ghcr_token (--password-stdin)
 5. IMAGE_TAG=<sha> docker compose pull
 6. docker compose run --rm app python manage.py migrate --noinput   (abort on failure:
    restore $SITE.bak, exit 1)
 7. docker compose up -d --no-build --remove-orphans ; systemctl reload nginx
 8. health: curl -fsS http://127.0.0.1/healthz (through host nginx), retry 12 x 5s
 9a. healthy  -> ln -sfn $D /opt/ims/current ; rm $SITE.bak ;
                 prune (keep 5 + current) ; docker image prune
 9b. unhealthy & PREV -> cp PREV/nginx/ims.conf $SITE ; nginx -t ;
                         (cd PREV && docker compose up -d --no-build --remove-orphans) ;
                         systemctl reload nginx ; health check PREV ; log result ; exit 1
 9c. unhealthy & no PREV -> exit 1 "no previous release" (placeholder config is gone;
                            nginx returns 502 until a good release is deployed)
```
- The compose project name is pinned (`-p ims`), so switching directories manages the same containers.
- The nginx config is validated (step 3) before anything irreversible, so a bad web server config never takes down a running release. nginx is only *reloaded* after the new containers are up, so it keeps serving the old config until then. A reload is graceful: in-flight requests finish.
- `deploy.sh` runs as root through SSM, so it can write `/etc/nginx` without a sudo setup. On the SSH backup path the operator runs it with `sudo`. Rollback is safe because migrations are backward-compatible (`app-operability` spec).

### D6. Lessons carried over from the earlier GitLab job

| Earlier job | Now |
|---|---|
| Fixed S3 key, overwritten each deploy | `releases/<sha>/`, immutable |
| Extract over one directory | Per-SHA directories plus a `current` symlink |
| `apt-get install awscli` during deploy | AWS CLI v2 installed by cloud-init; deploys don't change host packages |
| Poll loop with `\|\| echo InProgress`, no timeout | Explicit terminal states and a 15-minute deadline |
| Output truncated at about 24 KB | Full output to `ssm-logs/<sha>/` |
| `'$VAR'` spliced into a shorthand list | `params.json` built by `jq` |
| Separate `rollback.sh` | Rollback = deploy an older SHA (same code path) plus automatic rollback |
| Static CI credentials | OIDC bound to the `production` environment |

## Risks / Trade-offs

- [Seconds of downtime during `up -d`; a failing release is briefly live before rollback] → Accepted for a single instance; automatic rollback bounds it to about 1-2 minutes.
- [GHCR PAT expires and deploys fail at login] → Runbook covers rotation; the failure message names the login step.
- [Trivy findings in base image packages block deploys with no app change] → `--ignore-unfixed`, plus a documented `.trivyignore` process with an expiry date and justification for each entry.
- [SSM agent offline] → The 15-minute deadline fails the job clearly; SSH is the backup path for diagnosis.
- [Rollback cannot undo a destructive migration] → Expand/contract policy in the `app-operability` spec; reviewers check migrations for drops.
- [Scan problems surface only at merge, because `develop` doesn't build or scan] → Run Trivy locally before opening the PR; a failed scan on `main` blocks the deploy, so nothing unscanned ships.
- [Pre-merge verification is manual, not pipeline-driven] → The steps are scripted in `docs/deployment.md` and use the exact bootstrap commands the pipeline sends, so the same code path is tested.

## Migration Plan

All steps are run by the project owner.

1. Create the GitHub repository; push `develop` (and an initial `main`). Create the `production` environment with deployment branches restricted to `main` (optionally with required reviewers).
2. Add repository variables from `terraform output`.
3. Create the GHCR PAT (`read:packages`) and store it in `/ims/prod/ghcr_token`.
4. **Before merge (on `develop`):** the pipeline runs only tests, so the image and deploy path are exercised by hand:
   - build and push a test image to GHCR from your machine (`docker build` + `docker push ghcr.io/<owner>/ims:<sha>`)
   - upload a bundle to `s3://<bucket>/releases/<sha>/` and run the same bootstrap commands with `aws ssm send-command` (or over SSH with `sudo`)
   - this verifies a good deploy, automatic rollback, the nginx-config failure path, a missing parameter, and idempotency
   - manual test images should use a distinguishable tag prefix (e.g. `manual-<sha>`) and be deleted from GHCR afterwards, so only `main` builds remain
5. **Merge to `main`:** the first pipeline deploy happens here. Verify the full pipeline, serialisation and the `workflow_dispatch` rollback from `main`.

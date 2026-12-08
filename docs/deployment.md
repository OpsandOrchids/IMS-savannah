# Crafty Yarn IMS: Deployment

How a commit becomes a running release, how a release recovers, and how to operate the
pipeline. Infrastructure and access are in [runbook.md](runbook.md); the overall design
is in [architecture.md](architecture.md).

| Piece | File |
|---|---|
| Pipeline | [.github/workflows/pipeline.yml](../.github/workflows/pipeline.yml) |
| Runner side of a deploy (upload, SSM, wait) | [scripts/ssm-deploy.sh](../scripts/ssm-deploy.sh) |
| Host side of a deploy | [deploy/deploy.sh](../deploy/deploy.sh) |
| Scan exceptions | [.trivyignore](../.trivyignore) |

## Branching model

All work happens on `develop`. `main` is the only branch that ships.

```
 develop  --(push)------->  test
     |
     +--(PR to main)----->  test   (result shown on the PR)
     |
     v merge
 main     --(push)------->  test --> build & push --> trivy scan --> deploy
 main     --(manual run)-->                                          deploy   (any scanned SHA)
```

Three independent locks keep other branches away from production:
1. The `build`, `scan` and `deploy` jobs only run for `refs/heads/main`.
2. The GitHub `production` environment accepts deployments from `main` only.
3. The AWS deploy role trusts only OIDC tokens for this repository's `production`
   environment (change 3). Even a workflow edited on `develop` to remove the branch
   checks cannot get AWS credentials.

Images are only built from `main`, so every `<sha>` in GHCR is a commit that was
meant to ship. The trade-off: Trivy findings show up at merge time. To catch them
earlier, scan a local build before opening the PR (see [Vulnerability exceptions](#vulnerability-exceptions)).

## Pipeline stages and gates

| Stage | Runs when | Does | Fails when |
|---|---|---|---|
| **test** | every push to `main`/`develop`, every PR to `main` | `ruff`, `manage.py check`, `makemigrations --check`, `pytest` against PostgreSQL 16, `docker compose config` on the bundle, `shellcheck` on the scripts, `nginx -t` on `deploy/nginx/ims.conf` | any check fails |
| **build & push** | push to `main`, after test | builds `app/`, pushes `ghcr.io/<owner>/ims:<sha>` | build or push fails |
| **trivy scan** | after build | scans that exact digest; HIGH and CRITICAL with a fix available fail the run; report uploaded as an artifact | a fixable HIGH/CRITICAL finding not in `.trivyignore` |
| **deploy** | after a clean scan, or a manual run on `main` | checks `scanned-<sha>` exists, assumes the AWS role (OIDC), uploads the bundle, runs `deploy.sh` through SSM, waits up to 15 minutes, prints the host output | the tag is missing, or the host deploy is not `Success` in time |

Permissions are minimal: `contents: read` everywhere, `packages: write` only on build
and scan, `id-token: write` only on deploy. Deploys share the concurrency group
`deploy-prod` without cancellation, so a second deploy waits for the first.

### Promotion tags

| Tag | Set by | Meaning |
|---|---|---|
| `<sha>` | build | built from commit `<sha>` on `main` |
| `scanned-<sha>` | scan, on pass | that same digest passed the scan (proof kept for every release, needed for rollbacks) |
| `scanned` | scan, on pass | the most recently scanned image (convenience only; nothing deploys it) |

The scan job retags with `docker buildx imagetools create`, so all three tags point at
one digest; nothing is rebuilt. The host runs `IMAGE_TAG=<sha>`, so the image and the
bundle share one identifier.

## What a deploy does

### Runner side ([scripts/ssm-deploy.sh](../scripts/ssm-deploy.sh))

1. Package `deploy/` from the deployed commit and upload it to
   `s3://<bucket>/releases/<sha>/bundle.tar.gz`. Releases are immutable: the
   pipeline never overwrites another commit's bundle.
2. Build the SSM parameters with `jq` and send `AWS-RunShellScript` with the full
   output going to `s3://<bucket>/ssm-logs/<sha>/`.
3. The bootstrap on the host downloads and extracts the bundle into
   `/opt/ims/releases/<sha>/`, then runs `deploy.sh <sha> ghcr.io/<owner>/ims`.
4. Poll every 5 s until `Success`, `Failed`, `Cancelled`, `TimedOut` or `Cancelling`,
   with a 15-minute deadline. Print the host output (and errors on failure), and the
   S3 path of the full log. Anything but `Success` fails the job.

### Host side ([deploy/deploy.sh](../deploy/deploy.sh))

```
 1. remember the current release (/opt/ims/current)
 2. read /ims/prod/* -> <release>/.env (0600, root only)   missing parameter: stop, nothing changed
    + secrets/* (0400, owned by the reading container's UID), alertmanager.yml rendered
    + owners of /data/prometheus (65534) and /data/grafana (472)
 3. install the release's ims.conf, nginx -t              invalid: restore old file, stop
 4. docker login ghcr.io (PAT from Parameter Store)
 5. docker compose pull
 6. migrate with the NEW image (old release still serving) failure: restore nginx file, stop
 7. docker compose up -d ; nginx reload (graceful)
 8. GET http://127.0.0.1/healthz through host nginx, 12 x 5 s
 9. healthy   -> /opt/ims/current -> this release ; keep 5 releases ; prune images
    unhealthy -> automatic rollback (below) ; exit 1
```

- The compose project name is pinned to `ims`, so every release directory manages the
  same containers.
- nginx is validated before anything irreversible and reloaded only after the new
  containers are up, so a broken web server config never takes down a running release.
- Secret values are written only to the `.env` file; they never appear in the output
  or the S3 logs.

### Automatic rollback

If the health check fails, or anything fails after the containers are switched,
`deploy.sh`:
1. restores the nginx config that was active before the deploy,
2. starts the previous release's containers from its own directory (its own `.env`
   and image tag),
3. reloads nginx and health-checks the previous release,
4. exits non-zero either way, so the pipeline shows the failed release.

`current` keeps pointing at the previous release. On a **first deploy** there is
nothing to roll back to: the placeholder site comes back (503 "not yet deployed") and
the failed containers are left running for inspection.

Rollback is safe because migrations are backward-compatible (see
[Migration rule](#migration-rule-expand-then-contract)).

### Manual rollback (or redeploying any scanned commit)

**Actions > pipeline > Run workflow**, branch `main`, input `sha` = the full commit SHA.
Only the deploy job runs: it refuses a SHA without `scanned-<sha>`, checks out that
commit and deploys its bundle and image through the same path. A rollback is a deploy
of an older SHA, never a separate script.

```bash
gh workflow run pipeline --ref main -f sha=<full sha>     # with the GitHub CLI
```

## One-time GitHub setup

1. **Branches.** `main` must exist before you merge. Create it from the first commit,
   which has no workflow file, so creating it doesn't trigger a deploy:
   ```bash
   git push origin "$(git rev-list --max-parents=0 HEAD):refs/heads/main"
   ```
   Optionally protect `main`: require a pull request and the `test` check to pass.
2. **Environment.** Settings > Environments > New environment `production` >
   Deployment branches and tags > *Selected branches and tags* > add `main`.
   Optionally add yourself as a required reviewer.
3. **Environment variables** on `production` (Settings > Environments > `production` >
   Environment variables), from `terraform output` in `infra/terraform`. Only the
   deploy job reads them, and it runs in that environment, so they are visible only to
   jobs that pass the environment's `main`-only rule. No repository variables are
   needed.

   | Variable | Terraform output |
   |---|---|
   | `AWS_REGION` | `aws_region` |
   | `AWS_DEPLOY_ROLE_ARN` | `deploy_role_arn` |
   | `EC2_INSTANCE_ID` | `instance_id` |
   | `ARTIFACT_BUCKET` | `artifacts_bucket` |

   ```bash
   cd infra/terraform
   for v in aws_region:AWS_REGION deploy_role_arn:AWS_DEPLOY_ROLE_ARN instance_id:EC2_INSTANCE_ID artifacts_bucket:ARTIFACT_BUCKET; do
     gh variable set "${v#*:}" --env production --body "$(terraform output -raw "${v%%:*}" | tr -d '\r')"
   done
   ```
   No AWS secret belongs in GitHub: the deploy role is assumed through OIDC.
4. **Host registry credentials:** `/ims/prod/ghcr_username` and `/ims/prod/ghcr_token`
   (a classic PAT with only `read:packages`), see runbook §1.4.

## Verifying after merge

There is no separate pre-merge deploy: the first merge to `main` is the first deploy,
and it goes through the pipeline like every later one. Before that, the test stage on
`develop` already lints `deploy.sh` and `ssm-deploy.sh` with shellcheck and validates
the compose file and the nginx config. If the first deploy fails, `deploy.sh` brings
the placeholder site back; fix on `develop` and merge again.

1. Open a PR `develop` -> `main`; only `test` runs on it. Merge.
2. All four stages run. The first push creates the private `ims` package in GHCR,
   linked to this repository. Check that `scanned-<sha>` and `<sha>` have the same
   digest:
   `docker buildx imagetools inspect ghcr.io/opsandorchids/ims:<sha>` vs `:scanned-<sha>`.
3. The release serves:
   ```bash
   EIP=$(terraform -chdir=infra/terraform output -raw public_ip)
   curl -i "http://$EIP/healthz"            # 200 {"status": "ok"}
   curl -i "http://$EIP/metrics"            # 404 from nginx
   ```
   On the host, `readlink /opt/ims/current` shows `/opt/ims/releases/<sha>`.
4. Create the first user and, optionally, demo data (SSM session or SSH on the host):
   ```bash
   sudo bash -c 'cd /opt/ims/current && docker compose exec app python manage.py createsuperuser'
   sudo bash -c 'cd /opt/ims/current && docker compose exec app python manage.py seed_demo_data'
   ```
5. Manual rollback: run the workflow with the previous SHA; only deploy runs. Run it
   with a SHA that was never built on `main`; it fails at "Only scanned images deploy",
   before any AWS call.
6. Two quick merges: the second deploy waits for the first ("Waiting" on `deploy-prod`).

## Rotating the GHCR token

The host logs in to GHCR on every deploy with `/ims/prod/ghcr_token`. When it expires,
deploys fail at `logging in to ghcr.io`. Create a new classic PAT with only
`read:packages`, store it (runbook §1.4, `put_param ghcr_token`), and re-run the
deploy. Running containers are not affected by an expired token.

## Vulnerability exceptions

The scan fails on HIGH and CRITICAL findings that have a fix (`--ignore-unfixed`).
Fix them first: rebuild to pick up a patched base image, or bump the dependency.
OS packages fix themselves on a rebuild: the runtime stage runs `apt-get upgrade` and
the pipeline builds it with `pull: true` and `no-cache-filters: runtime`, so a re-run
after Debian publishes a fix passes. Push a commit (or re-run the failed workflow) to
rebuild.
Only when that is impossible, add the CVE to [.trivyignore](../.trivyignore) with a
comment giving the reason, the package, why it is not exploitable here and an expiry
date at most 30 days out. Remove or re-justify entries when they expire.

To scan before merging:
```bash
docker build --pull --no-cache-filter runtime -t ims:local app/   # built the way CI builds it
MSYS_NO_PATHCONV=1 docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  aquasec/trivy:0.58.1 image --severity HIGH,CRITICAL --ignore-unfixed ims:local
```
(`MSYS_NO_PATHCONV=1` is only needed in Git Bash.)

## Migration rule: expand, then contract

Automatic and manual rollback run the previous image against the already-migrated
database. Every migration must therefore work with the previous release's code:
- **Expand:** add tables, nullable columns or columns with defaults; the old code
  ignores them.
- **Contract:** remove or rename only in a later release, after no deployed code uses
  the old column.

Reviewers check every migration for drops and renames. Django migrations only roll
forward.

## Lessons from the earlier GitLab deploy job

| Earlier job | Now |
|---|---|
| Fixed S3 key, overwritten each deploy | `releases/<sha>/`, immutable |
| Extract over one directory | Per-SHA directories plus a `current` symlink |
| `apt-get install awscli` during deploy | AWS CLI v2 installed by cloud-init; deploys don't change host packages |
| Poll loop with `\|\| echo InProgress`, no timeout | Explicit terminal states and a 15-minute deadline |
| Output truncated at about 24 KB | Full output in `ssm-logs/<sha>/` |
| `'$VAR'` spliced into a shorthand list | Parameters built by `jq` |
| Separate `rollback.sh` | Rollback = deploy an older SHA (same code path) plus automatic rollback |
| Static CI credentials | OIDC bound to the `production` environment |

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| deploy: `scanned-<sha> does not exist` | the SHA was never built on `main`, or the scan failed |
| deploy: `Could not assume role` (`Not authorized to perform sts:AssumeRoleWithWebIdentity`) | the token's subject differs from the role's trust policy. See it in CloudTrail: `aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity --max-results 5 --query 'Events[].CloudTrailEvent' --output text \| grep -o '"userName":"[^"]*"'`. It must be `repo:<owner/repo>:environment:production` (environment name in lower case; `github_repository` with GitHub's exact case), or with IDs, `repo:<owner>@<id>/<repo>@<id>:environment:production`: then set `github_owner_id` and `github_repository_id` in Terraform |
| build: `permission_denied: write_package` | a package named `ims` already exists and is not linked to this repository; in its settings, grant the repository Write in **Manage Actions access** |
| host: `missing parameters: ...` | create the named parameter (runbook §1.4) |
| host: login fails | expired or wrong `ghcr_token` |
| host: `$'\r': command not found` | CRLF line endings in `deploy.sh`; see `.gitattributes` and run `git add --renormalize .` |
| job stuck then times out | SSM agent offline; check Fleet Manager, or use SSH (runbook §2) |
| `EC2_INSTANCE_ID` wrong after an instance replacement | update the `production` environment variable from `terraform output -raw instance_id` |

# Tasks

> Tasks marked **[operator]** are run by the project owner: repository and GitHub setup, commits and merges, AWS CLI commands, sessions on the instance and pipeline runs. The implementer writes files only. "Verify" steps in unmarked tasks are also run by the operator. All work happens on `develop`; group 6 starts only after the merge to `main`.

## 1. GitHub setup

- [ ] 1.1 [operator] Create the GitHub repository, push `develop` and an initial `main`, set `develop` as the working branch; verify both branches exist on GitHub
- [ ] 1.2 [operator] Create the `production` environment with deployment branches restricted to `main`; verify under Settings > Environments that the branch rule shows only `main`
- [ ] 1.3 [operator] Add repository variables `AWS_REGION`, `AWS_DEPLOY_ROLE_ARN`, `EC2_INSTANCE_ID`, `ARTIFACT_BUCKET` from `terraform output`; verify no AWS access key exists in repository secrets
- [ ] 1.4 [operator] Create a classic PAT with only `read:packages`, store it in `/ims/prod/ghcr_token` (plus `/ims/prod/ghcr_username`); verify from the host that `docker login ghcr.io` succeeds with those values

## 2. Workflow: test stage and branch gating

- [ ] 2.1 Write `.github/workflows/pipeline.yml` triggers (push `main`/`develop`, PR to `main`, `workflow_dispatch` with `sha`), minimal default permissions, and the `test` job (ruff, `manage.py check`, `makemigrations --check`, pytest with a postgres service, `docker compose config -q`, shellcheck, `nginx -t` on `ims.conf` in `nginx:stable`)
- [ ] 2.2 [operator] Push to `develop`; verify only `test` runs and no image appears in GHCR; push a model change without a migration and verify `test` fails

## 3. Workflow: build, scan and deploy jobs (gated to main)

- [ ] 3.1 Write the `build` job (buildx, GHCR login with `GITHUB_TOKEN`, push `:<sha>`, layer cache), gated on `test` and `refs/heads/main`
- [ ] 3.2 Write the `scan` job (Trivy on `:<sha>`, `HIGH,CRITICAL`, `--ignore-unfixed`, `--exit-code 1`, results uploaded as a workflow artifact; on pass `imagetools create` for `scanned-<sha>` and `scanned`), gated on `main`
- [ ] 3.3 Write the `deploy` job (environment `production`, concurrency `deploy-prod` without cancel, OIDC credentials, `scanned-<sha>` check, bundle tar + upload to `releases/<sha>/`, `jq`-built params, `send-command` with S3 output, polling with a 15-minute deadline and explicit terminal states, log printing, non-Success exit 1), gated on `main` push or `workflow_dispatch`
- [ ] 3.4 [operator] Push to `develop`; verify in the Actions UI that build, scan and deploy are shown as skipped

## 4. Host deploy script

- [ ] 4.1 Write `deploy/deploy.sh` per design D5 (strict mode, pinned project name, secret rendering with 0600 permissions and no echo, nginx site install + `nginx -t` with restore on failure, GHCR login, pull, migrate, up, nginx reload, health loop through port 80, `current` symlink, pruning)
- [ ] 4.2 Implement the automatic rollback branch (restore previous `ims.conf` and containers, reload, health check) and the first-deploy branch
- [ ] 4.3 Write `scripts/manual-deploy.sh` for operators: uploads a bundle to `releases/<sha>/` and sends the same SSM bootstrap commands the pipeline uses, then polls and prints the result

## 5. Pre-merge verification on the instance (develop)

- [ ] 5.1 [operator] Build and push a manual test image (`ghcr.io/<owner>/ims:manual-<sha>`) and run `scripts/manual-deploy.sh`; verify `curl http://<eip>/healthz` returns 200, `/metrics` returns 404, and `/opt/ims/current` points at the release
- [ ] 5.2 [operator] Deploy a test release whose `/healthz` returns 503; verify the deploy exits non-zero, the previous release serves 200 again, and `current` still points at it
- [ ] 5.3 [operator] Deploy a bundle with a deliberately broken `ims.conf`; verify the deploy aborts before touching containers and the running release keeps serving
- [ ] 5.4 [operator] Temporarily rename one `/ims/prod/*` parameter and deploy; verify it fails before containers change and names the missing parameter. Restore it, redeploy the current SHA, and verify it succeeds (idempotency)
- [ ] 5.5 [operator] Inspect the `ssm-logs/` output and the command output; verify no secret value appears. Delete the `manual-*` tags from GHCR

## 6. Post-merge verification (main)

- [ ] 6.1 [operator] Merge `develop` into `main`; verify all four stages run, `scanned-<sha>` and `<sha>` share a digest, and `curl http://<eip>/healthz` returns 200
- [ ] 6.2 [operator] Run `workflow_dispatch` from `main` with the previous SHA; verify only deploy runs and that release is served. Run it with an unscanned SHA and verify it fails before any AWS call
- [ ] 6.3 [operator] Merge two small commits in quick succession; verify the second deploy waits for the first
- [ ] 6.4 [operator] Optionally, on a throwaway branch from `main`, build from a base image with known fixable CRITICAL CVEs and confirm the scan job fails and no scanned tag is created; then delete the branch

## 7. Documentation

- [ ] 7.1 Write `docs/deployment.md` covering the branching model, pipeline stages and gates, promotion tags, the deploy flow including nginx handling, automatic and manual rollback, the pre-merge manual deploy procedure, PAT rotation, the `.trivyignore` policy, the lessons-learned table and the expand/contract migration rule
- [ ] 7.2 [operator] Commit to `develop`

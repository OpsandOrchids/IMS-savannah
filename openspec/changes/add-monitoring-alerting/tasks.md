# Tasks

> Tasks marked **[operator]** are run by the project owner: Terraform and AWS commands, sessions on the instance, commits, merges and pipeline runs. The implementer writes files only. "Verify" steps in unmarked tasks are also run by the operator. Work happens on `develop`; the pipeline is the only deploy path, so the on-instance checks in group 6 run after the merge to `main`.

## 1. SES and credentials

- [x] 1.1 Write the SES email identity and the send-only IAM user (with the `ses:FromAddress` condition) in `infra/terraform/`
- [ ] 1.2 [operator] Run `terraform apply` and click the verification link; verify `aws sesv2 get-email-identity` reports it verified
- [x] 1.3 Write `infra/scripts/ses-smtp-password.py` (AWS SigV4 SMTP password derivation) and add the SES steps (create access key, derive password, store `/ims/prod/smtp_username`, `smtp_password`, `alert_email`) to `docs/runbook.md`
- [ ] 1.4 [operator] Follow those runbook steps; verify with `swaks` (or `openssl s_client` + AUTH) from the host that SES accepts the credentials on port 587

## 2. Metrics collection

- [x] 2.1 Add prometheus, node-exporter, cadvisor, postgres-exporter and blackbox-exporter services to `deploy/docker-compose.yml` with the budgeted memory limits, Prometheus on `127.0.0.1:9090`, data on `${DATA_DIR}/prometheus`, `extra_hosts: host.docker.internal:host-gateway` on blackbox; add the `/data` ownership step to `deploy.sh`; verify `docker compose config -q` passes
- [x] 2.2 Write `deploy/prometheus/prometheus.yml` (30s interval, all scrape jobs, blackbox probe of `http://host.docker.internal/healthz`), the `--storage.tsdb.retention.time=7d` flag, and `deploy/blackbox/blackbox.yml`
- [x] 2.3 Enable prometheus_client multiprocess mode for the gunicorn workers (`on_starting` and `child_exit` hooks in `app/gunicorn.conf.py`, web server only) so `/metrics` sums all workers; tests in `app/tests/test_gunicorn_config.py`

## 3. Alerting configuration

- [x] 3.1 Write the alert rules from design D2 under `deploy/prometheus/rules/` with severity labels and summary/description annotations, plus `promtool test rules` unit tests for HealthcheckFailing and DiskFilling; verify `promtool check rules` and `promtool test rules` pass (via the official Prometheus image)
- [x] 3.2 Write `deploy/alertmanager/alertmanager.yml.tmpl` (SES smarthost `email-smtp.${AWS_REGION}.amazonaws.com:587`, `smtp_auth_password_file`, routing, repeat intervals, inhibit rule, `send_resolved`) and add the Alertmanager service (internal only, 64M); extend `deploy.sh` to render it with restricted `envsubst` and write `secrets/smtp_password` (0600); verify `amtool check-config` passes on a dummy-rendered copy

## 4. Dashboards

- [x] 4.1 Add the Grafana service (`127.0.0.1:3000`, 192M, data on `${DATA_DIR}/grafana`, admin password via `GF_SECURITY_ADMIN_PASSWORD__FILE`, anonymous access and sign-up disabled) and datasource provisioning
- [x] 4.2 Add provisioned dashboards (host, containers, PostgreSQL, Django app) as JSON under `deploy/grafana/dashboards/`

## 5. Pipeline checks and documentation

- [x] 5.1 Add `promtool check config`, `promtool check rules`, `promtool test rules` and `amtool check-config` (official images, dummy-rendered template) to the pipeline's test stage
- [ ] 5.2 [operator] Push to `develop`; verify the test stage passes, then push a broken PromQL expression and verify it fails
- [x] 5.3 Write `docs/monitoring.md` (architecture, access via SSM port forwarding, alert catalogue, test-alert command, memory budget, and the accepted risks with their production fixes)

## 6. Verification on the instance (after merge to main)

- [ ] 6.1 [operator] Commit to `develop`, merge to `main` and let the pipeline deploy the full stack; verify through SSM port forwarding that every Prometheus target is up and `docker stats` shows the budgeted limits
- [ ] 6.2 [operator] Verify Grafana: login through port forwarding works, anonymous access shows nothing, all four dashboards show data; ports 3000 and 9090 are unreachable from the internet
- [ ] 6.3 [operator] Post a test alert to Alertmanager's API from the host (documented command); verify the firing email and, after expiry, the resolved email
- [ ] 6.4 [operator] Stop the app container; verify the HealthcheckFailing email arrives within about 3 minutes and the resolved email after restarting it. Repeat with `systemctl stop nginx` to confirm the probe covers host nginx
- [ ] 6.5 [operator] Merge another release through the pipeline; verify earlier metrics are still queryable and dashboards are unchanged

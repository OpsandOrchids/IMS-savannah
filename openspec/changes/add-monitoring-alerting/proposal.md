# Proposal: Add monitoring and email alerting

## Why

A running system that no one can see is not operable. The environment needs metrics for the host, containers, database and app, dashboards to read them, and alerts that reach a human by email when something goes wrong, all within the single instance's 2 GB memory budget.

## What Changes

- Add to the compose stack (and so to the deployment bundle): Prometheus, Grafana, Alertmanager, node-exporter, cAdvisor, postgres-exporter and blackbox-exporter, using the memory limits already budgeted in change 2.
- Prometheus scrape configuration (30s interval, 7-day retention) and alert rules as code under `deploy/prometheus/`.
- Grafana provisioned from files: Prometheus datasource and dashboards for host, containers, PostgreSQL and the Django app. Admin password from Parameter Store, UI on `127.0.0.1:3000` only (reached through SSM port forwarding).
- Alertmanager sending email through **Amazon SES SMTP** (port 587); SMTP credentials rendered on the host from Parameter Store.
- Terraform additions: SES email identity for the alert address, and an IAM user restricted to sending email from that identity.
- Pipeline test stage additions: `promtool check config/rules` and `amtool check-config`.
- Accepted risks documented: monitoring runs on the instance it monitors; no TLS.

## Capabilities

### New Capabilities
- `metrics-monitoring`: Collecting, retaining and visualising metrics for the host, containers, database, app and end-to-end health, and how operators reach the monitoring UIs.
- `alerting`: Alert rules, routing and email delivery, including what conditions page the operator and how alerting is verified.

### Modified Capabilities
- None. The new services follow the existing `container-runtime` requirements (memory limits, loopback-only UIs, self-contained bundle), and the pipeline's existing "validate the deployment bundle" requirement covers the new config checks.

## Impact

- New: `deploy/prometheus/`, `deploy/alertmanager/`, `deploy/grafana/`, `deploy/blackbox/`; compose services; SES and IAM resources in `infra/terraform/`; `docs/monitoring.md`.
- Modified: `deploy/docker-compose.yml`, `deploy/deploy.sh` (renders the Alertmanager config and secret files), `.github/workflows/pipeline.yml` (config checks), `docs/runbook.md` (SES verification and SMTP credential steps).
- New parameters: `/ims/prod/smtp_username`, `/ims/prod/smtp_password`, `/ims/prod/alert_email` (already listed in change 3's runbook).

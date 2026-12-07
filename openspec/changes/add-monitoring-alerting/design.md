# Design: Add monitoring and email alerting

## Context

Monitoring runs on the same t3.small as the workload, within the memory budget set in `containerise-app/design.md` (D4). There is no Slack, so email is the channel, delivered through Amazon SES. UIs are private: loopback binding plus SSM port forwarding (change 3 outputs the command). Secrets come from `/ims/prod/*` and are rendered by `deploy.sh` (change 4).

## Goals / Non-Goals

**Goals:**
- Coverage of every layer: host, containers, database, app, end-to-end probe.
- Alerts as code, validated in CI, delivered by email, with low noise.
- Everything shipped through the existing bundle and pipeline, with no manual configuration on the host.

**Non-Goals:**
- Centralised logging (Loki, CloudWatch Logs). Logs stay in Docker's rotated json files and can be read through SSM.
- Off-host monitoring or high availability for monitoring (accepted risk below).
- Tracing, SLO tooling, on-call rotation.

## Decisions

### D1. Components and scrape topology
```
 prometheus (127.0.0.1:9090, 256M, 7d retention, data on /data/prometheus)
   |-- node-exporter:9100        host (mounts /, /proc, /sys read-only; sees /data)
   |-- cadvisor:8080             containers
   |-- postgres-exporter:9187    database (DSN from rendered .env)
   |-- app:8000/metrics          django-prometheus (internal network, not via proxy)
   |-- blackbox:9115 --probe--> http://host.docker.internal/healthz  (host nginx :80 -> app)
   +--> alertmanager:9093 (internal only) --> SES SMTP :587 --> alert email
 grafana (127.0.0.1:3000, 192M, data on /data/grafana, provisioned from deploy/grafana/)
```
The app runs 2 gunicorn workers, and a scrape reaches only one of them, so `app/gunicorn.conf.py` enables prometheus_client's multiprocess mode: the master's `on_starting` hook creates an empty `/dev/shm/prometheus-multiproc` and sets `PROMETHEUS_MULTIPROC_DIR` (inherited by the workers), `child_exit` marks exited workers dead, and django-prometheus's `/metrics` then sums all workers' files. It is set in the gunicorn master rather than the image so `manage.py` commands (including the deploy's `migrate`) keep the normal registry.

nginx runs on the host (change 2 D3), so the blackbox container reaches it via `extra_hosts: ["host.docker.internal:host-gateway"]`. The probe therefore exercises the full public path (host nginx, loopback-published app, database) and catches web server misconfiguration that scraping `app:8000` on the compose network would miss. Host nginx listens on all interfaces on port 80, including the Docker bridge gateway, so no extra nginx configuration is needed. Host nginx itself is not scraped (no exporter); its failures show up through this probe. *Alternative:* Grafana unified alerting instead of Alertmanager. Rejected: rules as files in Prometheus are the standard, reviewable and checkable with `promtool`.

### D2. Alert rules (`deploy/prometheus/rules/*.yml`)

| Alert | Expression (sketch) | For | Severity |
|---|---|---|---|
| HealthcheckFailing | `probe_success{job="blackbox-healthz"} == 0` | 2m | critical |
| PostgresDown | `pg_up == 0` | 1m | critical |
| TargetDown | `up == 0` | 5m | critical |
| High5xxRate | 5xx / all responses (django metrics) > 0.05 | 5m | warning |
| HostHighCpu | `1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.85` | 10m | warning |
| HostLowMemory | `node_memory_MemAvailable_bytes / MemTotal < 0.10` | 5m | critical |
| SwapHigh | swap used / swap total > 0.5 | 10m | warning |
| DiskFilling | filesystem used > 0.8 for `/` and `/data` | 10m | warning |
| ContainerRestarting | `changes(container_start_time_seconds{name!=""}[15m]) > 2` | 0m | warning |

CPU alerting on a burstable t3 is a credit-exhaustion early warning; `node_cpu` shows steal time when credits run out.

### D3. Alertmanager routing
`group_by: [alertname, instance]`, `group_wait 30s`, `group_interval 5m`; critical `repeat_interval 4h`, warning `12h`; `send_resolved: true`. An inhibit rule mutes `warning` while a `critical` with the same `component` fires. *Why `component`, not `instance`:* the alerts that belong together don't share an `instance` (HealthcheckFailing's instance is the probed URL, High5xxRate aggregates over the app target), so every scrape target carries a `component` label (app, db, host, containers, monitoring) that alerts inherit.

All monitoring services sit in the compose profile `monitoring`, which `deploy.sh` enables with `COMPOSE_PROFILES=monitoring` in the rendered `.env`. A local `docker compose up` keeps starting only db and app, without the host-rendered secrets the monitoring services need.

### D4. SES SMTP credentials
Terraform creates an `aws_sesv2_email_identity` for `var.alert_email` (verification link clicked once) and an IAM user `ims-alertmanager-smtp` whose only permission is `ses:SendRawEmail` with the `ses:FromAddress` condition set to the alert address. The operator creates its access key with the CLI and converts it to an SMTP password with AWS's documented signing algorithm (a short script `infra/scripts/ses-smtp-password.py`), then stores both under `/ims/prod/smtp_*`. *Alternative:* `aws_iam_access_key` in Terraform, which exposes `ses_smtp_password_v4`. Rejected: that puts the credential in Terraform state, breaking the "no secrets in state" rule from change 3. While in the SES sandbox, sender and recipient are the same verified address, which is enough for alerts.

### D5. Rendering Alertmanager config on the host
Alertmanager does not expand environment variables in its config. The bundle ships `alertmanager.yml.tmpl` containing `${ALERT_EMAIL}`, `${SMTP_USERNAME}` and `${AWS_REGION}`. `deploy.sh` renders it into the release directory, replacing only those three names (with bash string replacement after strict pattern checks on each value, so the host needs no `gettext-base`; CI renders with restricted `envsubst`), and writes the password to `secrets/smtp_password`, which Alertmanager reads via `smtp_auth_password_file`. Both files are mode 0400 and owned by the container's UID (65534), since root-only files would be unreadable inside the container. Grafana's admin password goes in through `GF_SECURITY_ADMIN_PASSWORD__FILE`; anonymous access and sign-up are disabled.

### D6. Persistence and ownership
`/data/prometheus` and `/data/grafana` on the EBS volume. cloud-init (change 3) creates them; `deploy.sh` sets ownership to the container UIDs (Prometheus 65534, Grafana 472) on every deploy, which is idempotent.

### D7. CI validation
The test stage runs `promtool check config deploy/prometheus/prometheus.yml`, `promtool check rules deploy/prometheus/rules/*.yml`, and `amtool check-config` against the template rendered with dummy values, all using the official images, so no tools need installing on the runner. `promtool test rules` covers HealthcheckFailing and DiskFilling with unit tests.

## Risks / Trade-offs

- [**Accepted:** monitoring dies with the instance; if the EC2 or Docker stops, no alert is sent] → Documented in `docs/monitoring.md` with the production fix: an external probe or a CloudWatch `StatusCheckFailed` alarm to SNS. Left out deliberately for cost and scope.
- [**Accepted:** no TLS. The UIs are only reachable through SSM, which is encrypted, so the exposure is the public app only] → Covered in change 1 and 2 risks; the `sslip.io` + Let's Encrypt upgrade path is noted.
- [Monitoring adds about 770 MB of limits on a 2 GB host] → The budget from change 2 accounts for it; HostLowMemory and SwapHigh alerts watch it.
- [SES sandbox and verification are manual one-time steps] → The runbook lists them; the end-to-end test alert verifies delivery.
- [cAdvisor is the heaviest exporter] → Run it with `--docker_only`, `--housekeeping_interval=30s` and disabled metric groups to fit 128 MB.

## Migration Plan

1. `terraform apply` the SES identity and IAM user; click the verification email.
2. Create the SMTP credentials and the `/ims/prod/smtp_*` and `alert_email` parameters.
3. Merge; the pipeline validates the configs and deploys the expanded stack.
4. Send the test alert; confirm the email arrives.

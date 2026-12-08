# Crafty Yarn IMS: Monitoring and alerting

What is monitored, how to reach the dashboards, which alerts email you and why, and how
to test that alerts arrive. Deployment is in [deployment.md](deployment.md); the SES
setup is in [runbook.md §1.6](runbook.md#16-ses-alert-email-change-5).

## Architecture

```
 EC2 t3.small (all containers in compose project "ims", network "ims")
 +---------------------------------------------------------------------------------+
 |  prometheus 127.0.0.1:9090  (30 s scrapes, 7 days, /data/prometheus)            |
 |    |-- app:8000/metrics             Django (django-prometheus)    component=app  |
 |    |-- blackbox:9115 -- probe -->   http://host.docker.internal/healthz          |
 |    |                                 = host nginx :80 -> app -> db  component=app |
 |    |-- postgres-exporter:9187       PostgreSQL                    component=db   |
 |    |-- node-exporter:9100           host CPU, memory, swap, disks component=host |
 |    |-- cadvisor:8080                per-container usage     component=containers |
 |    +-- rules/ims-alerts.yml --> alertmanager:9093 (no published port)           |
 |                                      +--> SES SMTP :587 (STARTTLS) --> email     |
 |  grafana 127.0.0.1:3000  (provisioned datasource + 4 dashboards, /data/grafana)  |
 +---------------------------------------------------------------------------------+
   operator laptop --SSM port forwarding--> 127.0.0.1:3000 / 127.0.0.1:9090
```

- Everything ships in the deployment bundle and deploys through the pipeline; nothing
  is configured by hand on the host. The services are in the compose profile
  `monitoring`, which `deploy.sh` enables in production (`COMPOSE_PROFILES=monitoring`
  in the rendered `.env`). A local `docker compose up` starts only db and app.
- The blackbox probe goes through **host nginx**, so it catches a broken web server,
  not only a broken app. nginx itself has no exporter; its failures show up here.
- The app's `/metrics` adds up all gunicorn workers: `app/gunicorn.conf.py` switches
  prometheus_client to multiprocess mode (files in `/dev/shm/prometheus-multiproc`).
  Without it, each scrape would see one worker's counters at random. The mode is
  set by the gunicorn master only, so `manage.py` commands are unaffected.
- Prometheus and Grafana data live on the EBS data volume and survive deploys.
  Alertmanager keeps silences in the container, so a deploy clears them.
- Every target has a `component` label (app, db, host, containers, monitoring). Alerts
  inherit it, and Alertmanager uses it to mute a component's warnings while one of
  its critical alerts fires.

| File | Purpose |
|---|---|
| [deploy/prometheus/prometheus.yml](../deploy/prometheus/prometheus.yml) | Scrape jobs and labels |
| [deploy/prometheus/rules/ims-alerts.yml](../deploy/prometheus/rules/ims-alerts.yml) | Alert rules |
| [deploy/prometheus/tests/ims-alerts.test.yml](../deploy/prometheus/tests/ims-alerts.test.yml) | Rule unit tests (CI) |
| [deploy/alertmanager/alertmanager.yml.tmpl](../deploy/alertmanager/alertmanager.yml.tmpl) | Routing and SES, rendered by `deploy.sh` |
| [deploy/blackbox/blackbox.yml](../deploy/blackbox/blackbox.yml) | The `/healthz` probe |
| [deploy/grafana/](../deploy/grafana/) | Datasource, dashboard provider, dashboard JSON |

## Access (SSM port forwarding)

Grafana and Prometheus listen on the host's loopback only; the security group never
opens 3000 or 9090. Forward a port through Session Manager (needs the
session-manager-plugin), from `infra/terraform`:

```bash
eval "$(terraform output -raw grafana_port_forward_command)"      # http://localhost:3000
eval "$(terraform output -raw prometheus_port_forward_command)"   # http://localhost:9090
```

Keep the session open while you use the UI; Ctrl+C ends it.

- **Grafana:** user `admin`, password `/ims/prod/grafana_admin_password`:
  ```bash
  MSYS_NO_PATHCONV=1 aws ssm get-parameter --name /ims/prod/grafana_admin_password \
    --with-decryption --query Parameter.Value --output text
  ```
  Anonymous access and sign-up are off. Dashboards are in the **IMS** folder.
- **Prometheus:** Status > Targets (every target should be UP) and Alerts.
- **Alertmanager** has no forwarded port. Its state is visible from Prometheus
  (Alerts) and from `amtool` inside its container (see the test alert below).

**The Grafana admin password is applied only when Grafana first creates its database**
in `/data/grafana`. Changing the parameter later has no effect; reset it on the host:
```bash
sudo docker exec -it ims-grafana-1 grafana cli admin reset-admin-password '<new password>'
```
then store the same value in `/ims/prod/grafana_admin_password`.

## Dashboards

| Dashboard | Shows |
|---|---|
| IMS / Host | CPU by mode (including steal), memory and swap, disk use for `/` and `/data`, disk I/O, load |
| IMS / Containers | CPU, memory against each `mem_limit`, network, restarts and OOM kills per container |
| IMS / PostgreSQL | up/down, connections (of 30), size, cache hit ratio, transactions, rows, deadlocks |
| IMS / Django app | end-to-end health, request rate by status, 5xx share, latency p50/p95/p99, top views, exceptions, query rate |

They are files in `deploy/grafana/dashboards/` and cannot be saved from the UI. To
change one, edit in Grafana, use *Export > Save to file*, replace the JSON in the
repository (keep its `uid`), and deploy.

## Alert catalogue

| Alert | Fires when | For | Severity | First checks |
|---|---|---|---|---|
| HealthcheckFailing | `/healthz` through host nginx fails | 2m | critical | `systemctl status nginx`; `docker compose ps`; app logs |
| PostgresDown | the exporter cannot reach PostgreSQL | 1m | critical | `docker compose ps db`; db logs; disk space on `/data` |
| TargetDown | any scrape target is unreachable | 5m | critical | the named container (`docker compose ps`) |
| High5xxRate | more than 5% of app responses are 5xx | 5m | warning | app logs for tracebacks; recent deploys |
| HostHighCpu | CPU above 85% (t3 credits running out) | 10m | warning | Host dashboard: steal time; `docker stats` |
| HostLowMemory | available memory below 10% | 5m | critical | Containers dashboard: memory against limits |
| SwapHigh | swap use above 50% | 10m | warning | as HostLowMemory |
| DiskFilling | `/` or `/data` above 80% | 10m | warning | `df -h`; `docker system df`; Prometheus retention |
| ContainerRestarting | a container started more than twice in 15 minutes | 0m | warning | `docker compose logs <service>`; OOM kills |

Every email names the alert, its severity, summary, description and labels (including
the target), and links to Prometheus at `http://localhost:9090` (open it through port
forwarding). A **resolved** email follows when the condition clears.

**Routing and noise** ([alertmanager.yml.tmpl](../deploy/alertmanager/alertmanager.yml.tmpl)):
grouped by alert name and instance; first email after 30 s, new alerts in a group
after 5 min; unresolved critical alerts repeat every 4 h, warnings every 12 h. While
a critical alert fires for a component, that component's warnings are not emailed:
an app outage (HealthcheckFailing) mutes High5xxRate.

A deploy recreates containers, so up to two deploys in 15 minutes stay below
ContainerRestarting's threshold; three in a row trigger it.

## Testing alerts end to end

**Test alert** (SSM session on the host). It goes straight to Alertmanager, so it tests
routing and SES delivery:
```bash
sudo docker exec ims-alertmanager-1 amtool alert add IMSTestAlert \
  severity=critical component=test \
  --annotation=summary="Test alert" \
  --annotation=description="Sent by hand to test email delivery." \
  --end="$(date -u -d '+5 minutes' +%Y-%m-%dT%H:%M:%SZ)" \
  --alertmanager.url=http://localhost:9093
```
The firing email arrives within about a minute; the resolved email about 5 to 10
minutes later, after the alert's end time passes. Check pending alerts with
`sudo docker exec ims-alertmanager-1 amtool alert query --alertmanager.url=http://localhost:9093`.

**Real condition:** `sudo docker stop ims-app-1`. HealthcheckFailing emails within about
3 minutes (2 min `for` plus a scrape and the 30 s group wait). `sudo docker start ims-app-1`
and the resolved email follows. `sudo systemctl stop nginx` does the same through the
web server (start it again afterwards).

**No email?**
1. Prometheus > Alerts: is the alert firing? If not, it is the rule or the target.
2. `sudo docker logs ims-alertmanager-1 --tail 50`: SMTP errors appear here.
   `535 Authentication Credentials Invalid` = wrong SMTP password or region (runbook
   §1.6); `554 Message rejected: Email address is not verified` = the address is not
   verified in SES or differs from `/ims/prod/alert_email`.
3. Check the spam folder: SES mail from a personal address is often filtered.

## Memory budget

| Service | Limit |
|---|---|
| db | 384 MB |
| app | 384 MB |
| prometheus | 256 MB |
| grafana | 192 MB |
| cadvisor | 128 MB |
| alertmanager | 64 MB |
| node-exporter | 48 MB |
| postgres-exporter | 48 MB |
| blackbox | 32 MB |
| **Total** | **1536 MB** of 2 GB, plus 2 GB swap |

cAdvisor must be v0.53 or later: current Docker Engine stores images in containerd,
and older cAdvisor releases then drop every container (log: `failed to identify the
read-write layer ID`), leaving the Containers dashboard empty.

cAdvisor is trimmed to fit (`--docker_only`, 30 s housekeeping, container labels not
copied, expensive metric groups disabled). Check actual use with
`sudo docker stats --no-stream`. HostLowMemory and SwapHigh watch the whole budget.

## Validation in CI

The pipeline's test stage, on every push:
- `promtool check config` (includes the rule files), `promtool check rules`,
  `promtool test rules` (HealthcheckFailing and DiskFilling unit tests),
- `amtool check-config` on the template rendered with dummy values (and a check that
  it has no placeholder `deploy.sh` doesn't know),
- `docker compose config` with the `monitoring` profile, and the dashboards' JSON.

The tools come from the same Prometheus and Alertmanager images the compose file runs.
An invalid PromQL expression fails `test`, so nothing is built or deployed.

## Accepted risks

| Risk | Why accepted | Production fix |
|---|---|---|
| Monitoring runs on the instance it monitors: if the EC2, Docker or the whole host fails, no alert is sent | Cost and scope of a single-instance demo | An external uptime probe (e.g. Route 53 health check or a hosted checker) and a CloudWatch `StatusCheckFailed` alarm to SNS email |
| No TLS on the public app | No domain | sslip.io hostname or a domain with Let's Encrypt on host nginx. The monitoring UIs are reached only through SSM, which is encrypted |
| Host network metrics come from node-exporter's own network namespace | Keeps node-exporter off the host network (no extra listener on the host) | Run node-exporter with `network_mode: host`, bound to 127.0.0.1 |
| SES sandbox: mail only to verified addresses | One alert address is enough | Request SES production access to email a team list |
| Alertmanager silences are lost on redeploy | Silences are rare here | Persist `/alertmanager` on the data volume |

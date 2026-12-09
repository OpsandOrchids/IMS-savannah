# Crafty Yarn IMS — Incident Response Handbook


## Purpose and scope

This handbook tells the engineer what to do when any of the nine Prometheus alerts fires for Crafty Yarn IMS.

Everything runs on one EC2 instance. There is no standby, so every critical alert should be treated as a possible full outage.

| Component | Where it runs | Notes |
| --- | --- | --- |
| NGINX | Host (systemd) | Proxies every request, including `/healthz`, to the app on `127.0.0.1:8000`; answers `/metrics` with 404 |
| Django app (`app`) | Docker Compose | gunicorn on port 8000, published on `127.0.0.1` only; serves its own static files (whitenoise); on the `ims` network |
| PostgreSQL (`db`) | Docker Compose | Port 5432, not published, reachable only on the `ims` network; data in `/data/postgres` on the EBS data volume |
| Prometheus, Alertmanager, Grafana | Docker Compose | Alerts sent by email over SMTP; Grafana reached on port 3000 via SSM port forwarding |
| Exporters | Docker Compose | Node, container and Postgres exporters feed the alerts below |
| Instance | AWS us-east-1, t3.small | Burstable CPU, encrypted EBS; deploys arrive through SSM Run Command |

Out of scope: AWS account incidents, Terraform state recovery and GitHub pipeline failures that have not reached the instance.

## Severity levels and response targets

The `severity` label on each alert sets the response. Critical means users are affected or will be within minutes. Warning means the system is degrading and will fail if nobody acts.

| Severity | Alerts | Acknowledge within | Mitigate within | Who acts |
| --- | --- | --- | --- | --- |
| Critical (SEL1) | HealthcheckFailing, PostgresDown, TargetDown, HostLowMemory | 15 min, any hour | 1 hour | Devops engineer; escalate at 30 min with no progress |
| Warning (SEL2) | High5xxRate, HostHighCpu, SwapHigh, DiskFilling, ContainerRestarting | 1 hour in working hours | Same working day | Devops engineer |

Promote a warning to critical when any of these is true:

- a warning is still firing after 1 hour and the trend is getting worse
- two or more warnings fire together, for example SwapHigh with ContainerRestarting
- DiskFilling reaches 90% on `/data`, where Postgres stops writing when the disk is full
- High5xxRate goes above 25%, which makes the site unusable for most users


## Incident lifecycle

Every alert follows the same six steps. Restore service first and find the root cause afterwards.

1. **Detect.** Alertmanager sends the alert email. Note the alert name, labels and the `startsAt` time.
2. **Acknowledge.** Log the start time, then add a silence in Alertmanager for that alert only, for at most 2 hours. This stops repeat emails during the work.
3. **Triage.** Run the universal checks in the next section, then open the alert's playbook. Decide the severity and whether other alerts are part of the same incident.
4. **Mitigate.** Take the lowest-risk action that restores service, such as a restart, a rollback or freeing disk space. Write down each command you run and when you ran it.
5. **Resolve.** Confirm the alert has cleared in Prometheus, `/healthz` returns 200 and the app works end to end. Remove the silence.
6. **Review.** For every critical incident, and for any warning that repeats within 7 days, write a post-incident review within 2 working days.


## First five minutes: universal triage

Run these checks for any alert before you open its playbook. Together they show whether the problem is the host, a container, the database or a deploy.

Connect with SSM Session Manager, or with SSH from the allowed IP:

```bash
1. aws ssm start-session --target <instance-id> --region us-east-1
2. sudo -i
3. cd /opt/ims/current
```

`/opt/ims/current` is a symlink to the live release, `/opt/ims/releases/<git sha>`. Its compose file and `.env` are what the `docker compose` commands below use, so run them from there.

Then run the snapshot:

```bash
1. uptime                                  
2. systemctl status nginx --no-pager       
3. curl -s -o /dev/null -w '%{http_code}\n' http://localhost/healthz
4. docker compose ps                       
5. docker stats --no-stream                
6. free -m                                 
7. df -h / /data                           
8. dmesg -T | grep -i -E 'oom|killed' | tail   
9. journalctl -u docker --since '-30 min' --no-pager | tail -50
10. readlink -f /opt/ims/current            
```

Check these as well:

- Look for a pipeline run or SSM Run Command in the last 2 hours. A deploy just before the alert is the most likely cause.
- Open the Host and Containers dashboards in Grafana through the SSM port forward to port 3000, set to the last 6 hours.
- In the EC2 console, look at the instance status checks and any scheduled events, and check `CPUCreditBalance` in CloudWatch.

If SSM and SSH both fail, the host itself is in trouble. Go to the instance recovery steps in Rollback and recovery.

## Availability incident response proceedures

These three alerts mean users may already have lost the site or the database. All three are critical.

### HealthcheckFailing (critical, 2m)

**Meaning.** `/healthz` requested through host NGINX has failed for 2 minutes. **Impact:** the site is probably down for every user.

**Diagnose.** First find out which layer has failed, then go to that cause.

```bash
1. curl -sv http://localhost/healthz          
2. curl -sv http://127.0.0.1:8000/healthz     
3. systemctl status nginx --no-pager; nginx -t
4. tail -50 /var/log/nginx/ims.error.log
5. docker compose ps app; docker compose logs --tail=200 app
```

| What you see | Likely cause | Action |
| --- | --- | --- |
| Direct curl gives 200, NGINX curl fails | NGINX stopped, a bad config, or the upstream address changed | `nginx -t`, then `systemctl restart nginx`; if the config is broken, restore the last good one |
| Both fail, `app` exited or restarting | App crash, a bad deploy, or a missing environment variable | Read the traceback in the logs; roll back if a deploy happened recently |
| Both fail, `app` up but unhealthy | gunicorn workers hung, or the database is unreachable | Check PostgresDown; `docker compose restart app` |
| 502 or 504 in the NGINX log | Upstream timeout, or workers out of memory | Check HostLowMemory and ContainerRestarting |
| Both fail and the disk is full | Logs or the database filled the disk | Go to DiskFilling |

**Mitigate.** Restart the failing layer. If the alert started within 30 minutes of a deploy, roll back to the previous image tag (see Rollback and recovery).

**Verify.** Both curls return 200. The app loads in a browser and a product list renders. The alert clears.

### PostgresDown (critical, 1m)

**Meaning.** `postgres_exporter` has not reached PostgreSQL for 1 minute. **Impact:** if the database really is down, every page that reads or writes data fails, and HealthcheckFailing will follow.

**Diagnose.** Rule out the exporter first.

```bash
1. docker compose ps db postgres-exporter
2. docker compose logs --tail=200 db
3. docker compose exec db pg_isready -U ims -d ims
4. df -h /data; du -sh /data/*            
5. dmesg -T | grep -i oom | tail          
```

| What you see | Likely cause | Action |
| --- | --- | --- |
| `pg_isready` says accepting, exporter down or erroring | Exporter crashed, or its credentials or DSN changed | Restart the exporter. Only monitoring is affected, so lower to warning |
| `db` exited, logs show `No space left on device` | `/data` is full | Free space (DiskFilling), then `docker compose up -d db` |
| `db` exited, kernel log shows an OOM kill | Memory pressure | `docker compose up -d db`, then follow HostLowMemory |
| `db` restarting, logs show permission or corruption errors | Volume ownership changed, or the data is damaged | Do not delete the volume. Escalate and prepare a restore from backup |
| `db` up, too many connections | Connection leak or a spike (`max_connections` is 30) | `docker compose restart app` to release connections; raise as a finding |

**Mitigate.** `docker compose up -d db`, then confirm `app` reconnects; restart `app` if it does not. The database files are a bind mount at `/data/postgres` on the EBS data volume, not a Docker volume, so `docker compose down` does not remove them. Never delete, move or change the ownership of `/data/postgres` by hand.

**Verify.** `pg_isready` returns accepting. `/healthz` returns 200. You can create and then delete a test product. The alert clears.

### TargetDown (critical, 5m)

**Meaning.** Prometheus could not scrape one target for 5 minutes. The `job` and `instance` labels name the target. **Impact:** it depends on the target. If the target is the `app` job, treat it as an outage. If it is an exporter, you have lost visibility, so other alerts may stay silent.

**Diagnose.**

```bash
1. docker compose ps                                  
2. docker compose logs --tail=100 <service>
3. docker compose exec prometheus wget -qO- http://<service>:<port>/metrics | head
```

In the Prometheus UI, the Status > Targets page shows the scrape error, such as connection refused, timeout or a DNS failure.

**Mitigate.**

- Container stopped: `docker compose up -d <service>`.
- Running, but Prometheus cannot reach it: check the container is on the `ims` network and the scrape port still matches `prometheus.yml`.
- Target is an exporter: lower to warning once you have confirmed `app` and `db` are healthy, but fix it the same day.

**Verify.** The target shows UP on the Targets page and the alert clears.

If Prometheus or Alertmanager is itself down, or the whole instance is down, no alerts reach you at all. There is no watchdog or external probe for this yet; it is an accepted risk (see the Accepted risks section of `docs/monitoring.md`).

## Application Incident Response Proceedures

These two warnings mean the site is up but parts of it are failing. Both are often caused by a deploy.

### High5xxRate (warning, 5m)

**Meaning.** More than 5% of app responses have been 5xx for 5 minutes. **Impact:** some users get errors, usually on particular pages or actions.

**Diagnose.**

```bash
1. docker compose logs --since 15m app | grep -E -A20 'Traceback|ERROR'
2. awk '$9 ~ /^5/' /var/log/nginx/ims.access.log | tail -50                
3. awk '$9 ~ /^5/ {print $9}' /var/log/nginx/ims.access.log | sort | uniq -c   
```

| Status mostly | Points to | Action |
| --- | --- | --- |
| 500 | A Django exception: a code bug, a missing migration, a missing environment variable | Read the traceback; roll back if it began with a deploy |
| 502 | gunicorn restarting or killed | Check ContainerRestarting and HostLowMemory |
| 504 | Slow queries, or workers saturated | Check HostHighCpu and Postgres load; `docker compose restart app` buys time |

**Mitigate.** If the errors began within 30 minutes of a deploy, roll back first and investigate afterwards. Every deploy runs `migrate` before switching, so a missed migration is unlikely; if one is, run `docker compose exec app python manage.py migrate` only after checking that the migration is safe to apply to live data.

**Verify.** The 5xx share stays under 1% for 15 minutes on the Grafana app panel, and the failing paths return 200.

### ContainerRestarting (warning, 0m)

**Meaning.** A container has started more than twice in 15 minutes. This fires at once, with no `for` delay. **Impact:** the service drops briefly on each restart. Crash loops on `app` or `db` usually escalate to HealthcheckFailing.

**Diagnose.**

```bash
1. docker compose ps                                              
2. docker compose logs --tail=300 <service>                      
3. docker inspect <container> --format '{{.State.ExitCode}} OOM={{.State.OOMKilled}}'
4. dmesg -T | grep -i -E 'oom|killed process' | tail
```

| Exit signal | Likely cause | Action |
| --- | --- | --- |
| `OOMKilled=true` or exit 137 | Container hit its memory limit, or host memory ran out | Go to HostLowMemory; raise the limit only if usage is legitimate |
| Exit 1 with a traceback on start | Bad configuration, a missing secret or migration, or the dependency is not ready | Fix the configuration, or roll back the deploy |
| Exit 0 and restarting | The main process stopped cleanly and `restart: unless-stopped` started it again. A failing healthcheck does not cause this: Docker only marks the container unhealthy, it does not restart it | Read the last log lines before the exit to see why the process stopped |
| An exporter only | Credentials, or a version mismatch | Low urgency; fix the same day |

**Mitigate.** Stop the loop before you debug it. If the container keeps crashing, stop that one service with `docker compose stop <service>` (never `app` or `db` without a plan) or roll back.

**Verify.** The restart count stays the same for 15 minutes and `docker compose ps` shows the service as healthy.

## Host resource incident response proceedures

A t3.small has 2 vCPUs and 2 GiB of memory. The app, Postgres and the full monitoring stack all share them, so memory is the tightest limit.

### HostHighCpu (warning, 10m)

**Meaning.** CPU has been above 85% for 10 minutes. **Impact:** requests slow down. If CPU credits run out in standard mode, the instance is throttled to its baseline and everything slows at once.

**Diagnose.**

```bash
1. top -b -n1 | head -20                  
2. docker stats --no-stream              
3. aws ec2 describe-instance-credit-specifications --instance-ids <id>   
```

In CloudWatch, look at `CPUCreditBalance` and `CPUSurplusCreditBalance` for the last 24 hours.

| What you see | Likely cause | Action |
| --- | --- | --- |
| High steal, credit balance near 0 | Credits exhausted (standard mode) | Short term: switch to unlimited or stop the CPU-heavy work. Long term: resize the instance |
| `app` high, no steal | A traffic spike, or a slow endpoint that loops | Check the access log for hot paths and any abusive client IPs |
| `db` high | Expensive queries, missing indexes | Look at `pg_stat_activity` for long-running queries |
| `prometheus` high | Too many series, or heavy queries in Grafana | Close dashboards with heavy queries; review the scrape interval |

**Mitigate.** Restart the runaway container, or cancel the runaway query with `SELECT pg_cancel_backend(<pid>);`. In unlimited mode, extra credits cost money, so note the cost in the incident record.

**Verify.** CPU stays under 70% for 15 minutes and the credit balance is rising again.

### HostLowMemory (critical, 5m)

**Meaning.** Available memory has been below 10% (about 200 MiB) for 5 minutes. **Impact:** the kernel OOM killer is about to kill a process, and it often picks Postgres or gunicorn.

**Diagnose.**

```bash
1. free -m
2. docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}'
3. ps aux --sort=-rss | head -10
4. dmesg -T | grep -i -E 'oom|killed process' | tail
```

In the Containers dashboard, compare each container's memory against its limit and look at the 6-hour trend.

| What you see | Likely cause | Action |
| --- | --- | --- |
| One container rising steadily | A memory leak, often in gunicorn workers | Restart it. gunicorn already recycles each worker after about 1,000 requests (`app/gunicorn.conf.py`), so a leak that still reaches the limit is fast and needs a code fix |
| `app` high after a deploy | New code, or more workers | Roll back, or reduce the gunicorn worker count |
| `prometheus` high | Too many series, or a long retention | Lower the retention; drop unused metrics |
| A container sits at its `mem_limit` | The limit is too low for real usage | Every service already has a `mem_limit`. Raise one only if the total still fits the memory budget in `deploy/README.md` |

**Mitigate.** Restart the biggest non-database consumer first. Restart `db` only as a last resort, and only after `app` has been stopped cleanly.

**Verify.** Available memory stays above 20% for 15 minutes and there are no new OOM lines in `dmesg`.

### SwapHigh (warning, 10m)

**Meaning.** More than 50% of swap has been in use for 10 minutes. **Impact:** the host is paging, so latency rises sharply and the disk works harder. It usually comes before HostLowMemory or follows it.

**Diagnose.** Follow HostLowMemory. To see which processes are in swap, run `for f in /proc/*/status; do awk '/Name|VmSwap/' $f; done | paste - - | sort -k4 -n | tail`.

**Mitigate.** Fix the memory pressure first. Swap usage only falls after the pressure is gone. To force a clean slate once memory is free, run `swapoff -a && swapon -a`, but only when free memory is larger than the swap in use.

**Verify.** Swap use stays under 25% and `vmstat 5` shows `si`/`so` close to 0.

If SwapHigh repeats every week, the instance is too small for this stack. Size up to a t3.medium, or move monitoring off the instance.

## Storage incident response proceedures

### DiskFilling (warning, 10m)

**Meaning.** `/` or `/data` has been more than 80% full for 10 minutes. **Impact:** none yet. At 100% on `/data`, Postgres stops accepting writes and may crash. At 100% on `/`, Docker, NGINX logging and SSM can all fail.

**Diagnose.**

```bash
1. df -h / /data
2. docker system df                                    
3. du -xh --max-depth=2 / 2>/dev/null | sort -h | tail -15
4. du -sh /var/lib/docker/containers/*/*-json.log | sort -h | tail   
5. du -sh /data/* | sort -h
```

| Largest consumer | Safe action |
| --- | --- |
| Old images, one per release (git SHA) | Each successful deploy keeps the images of the last 5 releases and removes the rest. If space is still short, remove images of releases older than the previous one with `docker image rm <repo>:<sha>`, never the running or previous tag |
| Container JSON logs | Already capped at 3 × 10 MB per container (compose and `/etc/docker/daemon.json`). Large logs point to a container outside the stack; truncate with `truncate -s 0 <file>` |
| Prometheus TSDB | Lower `--storage.tsdb.retention.time`, or set `retention.size`, then restart Prometheus |
| Postgres data or WAL | Never delete files by hand. Check for runaway tables or stuck replication slots, then grow the volume |
| `/var/log/nginx`, journald | `journalctl --vacuum-size=200M`; check that logrotate runs |

**Mitigate.** Free space with the safe actions above until usage is under 70%. If the growth is real, grow the EBS volume: change `data_volume_size_gb` (or `root_volume_size_gb`) in Terraform and run `terraform apply`. Then, on the instance, for `/data` run `resize2fs` on the device (the filesystem is on the whole device, with no partition); for `/` run `growpart` on the root partition first, then `resize2fs`. No reboot is needed.

**Verify.** `df -h` shows less than 70% used, and the growth rate in Grafana has flattened.

## Rollback and recovery

Roll back first whenever an alert starts within 30 minutes of a deploy.

### Roll back the app image

A failed deploy already rolls itself back: if the new release fails its health check, `deploy.sh` starts the previous release again and `current` keeps pointing at it. Roll back by hand only when a release passed its health check but is still bad.

Each build pushes an image to GHCR tagged with the full git SHA, and each release lives in `/opt/ims/releases/<sha>`. To roll back, deploy the previous good SHA:

1. **Preferred:** in GitHub, **Actions > pipeline > Run workflow** on `main`, with `sha` set to the full SHA of the last good release. Only the deploy job runs, through the same SSM path as every deploy.
2. **If GitHub is unavailable:** on the instance, rerun that release's own deploy script. The last 5 releases and their images are kept on the host.

```bash
1. ls -t /opt/ims/releases
2. readlink -f /opt/ims/current
3. cd /opt/ims/releases/<previous-sha>
4. bash deploy.sh <previous-sha> ghcr.io/<owner>/ims
5. curl -s -o /dev/null -w '%{http_code}\n' http://localhost/healthz
```

Do not edit `IMAGE_TAG` in a release's `.env` by hand: every deploy renders `.env` again from Parameter Store. A rollback does not undo a database migration. If the failing deploy included one, check that the old code works with the new schema before rolling back.

### Back up the database before risky work

Take a dump before you restart a database that is misbehaving, grow its volume, or run migrations by hand:

```bash
mkdir -p /data/backups
docker compose exec -T db pg_dump -U ims -Fc ims > /data/backups/pre-incident-$(date +%F-%H%M).dump
```

The instance role cannot write these dumps to S3: it may only write under `ssm-logs/` in the artifacts bucket. The off-instance copy is the daily EBS snapshot of the data volume (7 kept); restore steps are in `docs/runbook.md`.

### Instance unreachable

Use these steps when neither SSM nor SSH connects:

1. In the EC2 console, check the status checks. A failed system check is an AWS problem; a failed instance check is the operating system.
2. Read the console output: **Actions > Monitor > Get system log**. Look for kernel panics, OOM or a full disk at boot.
3. Reboot the instance. If that does not help, stop and then start it, which moves it to new hardware. The EBS volumes survive, and the public address stays the same because it is an Elastic IP.
4. After it starts, run the universal triage. Every service has `restart: unless-stopped`, so the containers start again with Docker; check that `/data` is mounted (`mountpoint /data`) before trusting the database.

## Communication, escalation and review

Post a status update when a critical incident starts, every 30 minutes while it runs, and when it is resolved. Warnings need only the incident record.


### Post-incident review

Write a blameless review within 2 working days.

| Field | Content |
| --- | --- |
| Summary | One or two sentences: what broke, for how long, who was affected |
| Timeline | Times in EAT: alert fired, acknowledged, mitigated, resolved |
| Detection | Which alert fired, and whether it fired early enough |
| Root cause | The technical cause and the condition that let it happen |
| What went well and what did not | Including gaps in this handbook |
| Actions | Each with an owner and a due date; include changes to alert rules and this handbook |



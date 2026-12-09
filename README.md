# Crafty Yarn IMS

Submission for the Savannah Informatics DevOps Engineer take-home assessment.

Crafty Yarn is a small inventory management app built with Django and PostgreSQL. It runs in Docker containers on an AWS EC2 instance that Terraform provisions. A GitHub Actions pipeline tests, builds, scans and deploys it, and Prometheus and Grafana monitor it, with alerts sent by email through Amazon SES.

**Start here:** [Implementation report](docs/Devops_Assessment_Implementation_Report.md). It covers my approach, the challenges per task, time spent, AI usage and the AI reflection answers.

## Architecture

```text
                     GitHub Actions
          test -> build -> Trivy scan -> deploy
                  |                       |
              image to GHCR       bundle to S3, deploy via SSM
                                          |
Internet --HTTP :80--> EC2 (Ubuntu 24.04, Elastic IP, VPC + public subnet)
                         |
                         host NGINX --> app (Django + gunicorn) --> PostgreSQL
                                          |                            |
                                          +---- /data (EBS volume) ----+
                         Prometheus, Alertmanager, Grafana and exporters
                         (loopback only, reached over SSM port forwarding)
```

## Where each task lives

| Task | What | Where |
|---|---|---|
| 1. Version control | Django and PostgreSQL app, `develop` → `main` through pull requests | [app/](app/) |
| 2. Containerisation | Multi-stage `Dockerfile`, Compose stack | [app/Dockerfile](app/Dockerfile), [deploy/docker-compose.yml](deploy/docker-compose.yml) |
| 3. Cloud infrastructure | EC2 instance, Elastic IP, security group, cloud-init, host NGINX | [infra/terraform/](infra/terraform/), [infra/cloud-init/](infra/cloud-init/), [deploy/nginx/](deploy/nginx/) |
| 4. Cloud storage | Private S3 bucket for deployment bundles and deploy logs | [infra/terraform/artifacts.tf](infra/terraform/artifacts.tf), [scripts/ssm-deploy.sh](scripts/ssm-deploy.sh) |
| 5. Infrastructure as code | Terraform for the VPC, subnet, instance, storage and IAM; a separate root for the state bucket | [infra/terraform/](infra/terraform/), [infra/bootstrap/](infra/bootstrap/) |
| 6. CI/CD | Test, build, scan and deploy through GitHub OIDC, S3 and SSM, with automatic rollback | [.github/workflows/pipeline.yml](.github/workflows/pipeline.yml), [deploy/deploy.sh](deploy/deploy.sh) |
| 7. SRE | Prometheus, Grafana, Alertmanager, nine alert rules with unit tests, incident response handbook | [deploy/prometheus/](deploy/prometheus/), [deploy/grafana/](deploy/grafana/), [deploy/alertmanager/](deploy/alertmanager/), [Incident Response Handbook](docs/Incident%20Response%20Handbook.md) |
| Bonus. Virtualization | KVM VM on WSL2 with libvirt and cloud-init | [Implementation report, Bonus task](docs/Devops_Assessment_Implementation_Report.md#bonus-task) |

## Repository layout

```text
app/        Django application, tests and Dockerfile
deploy/     Release bundle: Compose stack, deploy script, NGINX site, monitoring config
infra/      Terraform (bootstrap state bucket and main stack) and the cloud-init template
scripts/    Pipeline helper that delivers a release through SSM
docs/       Report, incident handbook, architecture, deployment, monitoring and runbook
openspec/   OpenSpec changes (proposal, design, specs, tasks) used to plan each stage
```

## Documentation

| Document | Contents |
|---|---|
| [Implementation report](docs/Devops_Assessment_Implementation_Report.md) | Approach per stage, challenges, time spent, AI usage and reflection |
| [Incident Response Handbook](docs/Incident%20Response%20Handbook.md) | Severity levels, triage, a playbook per alert, rollback and recovery |
| [Architecture](docs/architecture.md) | System overview, environment variables, migration policy, accepted risks |
| [Deployment](docs/deployment.md) | Branching, pipeline stages and gates, rollback, one-time GitHub setup |
| [Monitoring](docs/monitoring.md) | Metrics, dashboards, alert catalogue, testing alerts, memory budget |
| [Runbook](docs/runbook.md) | Provisioning order, secrets, SES setup, access, restore and teardown |
| [app/README.md](app/README.md) | Running and testing the app locally |
| [deploy/README.md](deploy/README.md) | Running the container stack locally, bundle layout, memory budget |

## Run it locally

Requires Docker with Compose v2. From the `deploy/` directory:

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec app python manage.py migrate
docker compose exec app python manage.py createsuperuser
docker compose exec app python manage.py seed_demo_data   # optional demo data
```

Then open http://localhost:8000/. Health check: `curl -i http://localhost:8000/healthz`.

To provision the AWS environment, follow the [runbook](docs/runbook.md).

## Security notes

- No secrets are stored in the repository. Production secrets live in SSM Parameter Store and are rendered on the host at deploy time. `.env`, `*.tfvars` and the Terraform backend file are git-ignored.
- The pipeline has no long-lived AWS keys: it assumes an IAM role through GitHub OIDC, limited to this repository's `production` environment.
- Only port 80 is open to the internet; SSH is limited to the admin's IP. The app, database and monitoring ports are bound to loopback or the internal Docker network.
- Plain HTTP with no TLS is an accepted risk, because there is no domain. See [Accepted risks](docs/architecture.md#accepted-risks).

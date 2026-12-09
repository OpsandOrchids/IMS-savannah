# DevOps Assessment Implementation Report

## Overview

This report walks through how I implemented the DevOps engineer assessment: the decisions I made, the steps I took, and where I used AI.

The deliverable is Crafty Yarn, a small inventory app built with Django and PostgreSQL. The app runs in containers on an AWS EC2 instance that Terraform provisions. A four-stage GitHub Actions pipeline deploys it, and Prometheus and Grafana monitor it, with alerts sent by email.

## Tooling

I used Claude Code with the OpenSpec framework. OpenSpec is lightweight and takes work through a fixed sequence of steps, which suited a project of this size.

The workflow ran in three steps:

1. **Explore.** I started with a brain dump of my plan for each stage, then used the explore step to check it against the assessment, find the gaps I had skimmed over and build the plan up from there.
2. **Plan.** Once the plan was settled, OpenSpec turned it into a change with a proposal, design, specs and tasks.
3. **Apply.** I applied the plan one stage at a time.

I set a clear boundary for the agent. It generated boilerplate for the application and configuration files. I did the implementation, infrastructure provisioning and deployment myself.

## Implementation stages

I worked through the seven assessment tasks in five stages, followed by the bonus task.

| Stage | Scope | Assessment tasks | Time spent |
|---|---|---|---|
| 1 | Git setup and app scaffolding | Task 1 | 2 hrs |
| 2 | Containerisation | Task 2 | 45 mins |
| 3 | Infrastructure on AWS | Tasks 3, 5 and part of 4 | 2 hrs |
| 4 | Pipeline and deployment | Task 6 and part of 4 | 2 hrs 30 mins |
| 5 | Monitoring and alerting | Task 7 | 1 hr |
| | | **Total** | **8 hrs 15 mins** |

### Stage 1: Git setup and app scaffolding (Task 1)

I initialised the Git repository and created a `develop` branch. All project files and the fixes needed to get the app working end to end went to `develop` first. I merged to `main` only after confirming that the app and its configuration worked on `develop`.

### Stage 2: Containerisation (Task 2)

I wrote the files needed to containerise the app: `Dockerfile`, `docker-compose.yml`, `.dockerignore` and the NGINX configuration.

Both the Django app and PostgreSQL run in containers on a private Docker network. The database publishes no ports, so only containers on that network can reach it, and the app's port is published on the host's loopback address only (`127.0.0.1:8000`). NGINX runs on the host and sits in front of the app as a reverse proxy.

Container hardening:

- The app container runs as an unprivileged user (UID 10001). The PostgreSQL container starts as root and its entrypoint drops to the `postgres` user before the server starts.
- Resource limits are set so that no container can exhaust the host.

### Stage 3: Infrastructure provisioning (Tasks 3, 4 and 5)

The app is hosted on AWS. Terraform provisions every resource:

- **Networking:** one VPC, one subnet and an internet gateway
- **Compute:** one Ubuntu EC2 instance with an Elastic IP
- **Storage:** two S3 buckets, one for Terraform state and one for deployment bundles

#### IAM roles

| Role | Service | Permissions |
|---|---|---|
| GitHub OIDC deploy role | S3 | `PutObject` on `releases/*`<br>`GetObject` on `ssm-logs/*`<br>`ListBucket` limited to the `ssm-logs/` prefix |
| GitHub OIDC deploy role | SSM | `ssm:SendCommand` on this instance and the `AWS-RunShellScript` document only<br>`ssm:GetCommandInvocation`, `ssm:ListCommandInvocations`, `ssm:ListCommands`, `ssm:DescribeInstanceInformation` (these do not support resource-level permissions) |
| Instance role | S3 | `GetObject` on `releases/*`<br>`ListBucket` limited to the `releases/` prefix<br>`PutObject` on `ssm-logs/*`<br>`GetEncryptionConfiguration` on the artifacts bucket |
| Instance role | SSM | `AmazonSSMManagedInstanceCore` managed policy<br>`ssm:GetParametersByPath`, `ssm:GetParameters`, `ssm:GetParameter` on `parameter/ims/prod/*`<br>Explicit deny on reading any other parameter |

The deploy role can only be assumed by GitHub Actions jobs running in this repository's `production` environment.

#### Security group

- Allows inbound HTTP on port 80. Port 443 is not open: there is no domain, so the app is served over plain HTTP (an accepted risk, see [architecture.md](architecture.md#accepted-risks)).
- Allows inbound SSH (port 22) from my IP address only. The assessment requires SSH access, and I keep it as a backup: deployments and dashboard access go through SSM.
- Blocks all other ports.

#### Instance access

SSM Session Manager is my main way into the instance, and the pipeline also uses SSM to run deployments. The assessment requires SSH access, so SSH is set up as a backup, limited to my IP address and hardened through cloud-init (see below).

#### Cloud-init

Cloud-init runs when the instance first boots and installs:

- `ca-certificates`
- `curl`
- `unzip`
- `jq`
- Docker Engine and the Compose plugin
- AWS CLI
- NGINX

It also adds an SSH hardening file that disables password login, blocks root login and restricts SSH access to the default user.

#### Resource dependencies (Task 5)

To keep resources and data persistent, the Elastic IP and the data volume are provisioned as separate resources from the EC2 instance. If the instance is replaced, the new one is reattached to both, so it keeps the same public address and the same data. The cloud-init configuration is given the data volume's ID, which it uses to find the volume and mount it at `/data`. The PostgreSQL container stores its data there, so no data is lost when the instance changes.

### Stage 4: Pipeline and deployment (Tasks 4 and 6)

The pipeline runs on GitHub Actions in four stages and starts on a merge or push to `main`.

| Stage | Runs after | Actions |
|---|---|---|
| Test | Merge or push to `main` | Runs the Django test suite |
| Build and push | Tests pass | Builds the app image, tags it and pushes it to GHCR |
| Scan | Build succeeds | Pulls the image from GHCR, runs a Trivy vulnerability scan, tags the image as scanned and pushes it back. The pipeline fails on any critical or high finding. |
| Deploy | Scan passes | Compresses the deployment bundle and uploads it to S3, connects to the EC2 instance through SSM, downloads the bundle, fetches secrets from SSM Parameter Store and runs the deploy script |

The deployment bundle holds every file the EC2 instance needs for a deployment: the Compose file, the deploy script and the NGINX configuration. It also carries the Prometheus alert rules and the Grafana data sources and dashboards.

#### Challenge: Trivy findings

The first scans on `main` failed. Trivy found fixable high and critical vulnerabilities in Debian packages of the `python:3.12-slim` base image, such as `openssl` and `zstd`. The fixes had been published after the base image was built, so they were not in the image yet.

Rather than add exceptions to `.trivyignore`, I fixed them at build time:

- The runtime stage of the `Dockerfile` now runs `apt-get upgrade`, so it installs the current Debian security fixes.
- The build step pulls the newest base image (`pull: true`) and always rebuilds the runtime stage without cache (`no-cache-filters: runtime`). A cached layer would keep the old, vulnerable packages. The builder stage, which builds the Python wheels, stays cached.

After this change the scan passed, and `.trivyignore` holds no exceptions.

### Stage 5: Monitoring and alerting (Task 7)

Prometheus and Grafana run on the same EC2 instance as the app. I reach the Grafana dashboard by forwarding its port to my machine over SSM. Alerts go to my email through Amazon SES.

#### Monitoring components

| Component | Monitors |
|---|---|
| Node Exporter | EC2 host |
| cAdvisor | Containers |
| Postgres Exporter | Database |
| Django metrics endpoint | Application |
| Blackbox Exporter | NGINX |
| Alertmanager | Sends alerts by email through SES |

#### Alert rules

- `HealthcheckFailing`
- `PostgresDown`
- `TargetDown`
- `High5xxRate`
- `HostHighCpu`
- `HostLowMemory`
- `SwapHigh`
- `DiskFilling`
- `ContainerRestarting`

#### Challenge: cAdvisor showed no containers

After the first monitoring deploy, the Containers dashboard in Grafana was empty. cAdvisor was running, but it's dashboard showed no data was being fetched and recorded

Current Docker Engine stores images in containerd by default, and the cAdvisor release I started with (`gcr.io/cadvisor/cadvisor:v0.49.1`) does not understand that storage. Support was added in v0.53, and new releases are published on `ghcr.io` instead of `gcr.io`. I moved to `ghcr.io/google/cadvisor:v0.60.6` and mounted `/var/lib/containerd` into the container read-only, so cAdvisor can read containerd's image data. The containers then appeared on the dashboard.

## Bonus task

My PC runs Windows 11 and KVM needs a Linux host, so I ran KVM inside WSL2 Ubuntu using nested virtualization, and managed the VM with libvirt, QEMU and `virt-install`. I chose KVM over Hyper-V or VirtualBox because it is the hypervisor the task suggests, it has the most virtualization features to show, and it let me reuse the cloud-init approach from the main assessment.

### Setup

1. Enabled KVM in WSL2 and installed `qemu-kvm`, `libvirt-daemon-system`, `virtinst` and `cloud-image-utils`, then added my user to the `kvm` and `libvirt` groups.
2. Downloaded the Ubuntu 24.04 cloud image as a shared, read-only base image and created two disks: a 20G qcow2 copy-on-write overlay on the base image for the root disk, and a separate 10G qcow2 data disk.
3. Wrote a cloud-init configuration that adds my SSH public key, disables password and root logins, and formats the data disk and mounts it at `/data` by label.
4. Gave the VM a stable IP address (`192.168.122.50`) with a static MAC address and a DHCP reservation on libvirt's default network.

### SSH access

The VM accepts key-based SSH only. Connecting from the Windows host:

```text
$ ssh ims-vm
Enter passphrase for key '~/.ssh/ims_vm_ed25519':
Welcome to Ubuntu 24.04.5 LTS (GNU/Linux 6.8.0-147-generic x86_64)
...
  Usage of /:   10.2% of 18.33GB   Users logged in:         0
  Memory usage: 9%                 IPv4 address for enp1s0: 192.168.122.50
...
ubuntu@ims-vm:~$
```

### Resource allocation

I sized the VM to match the t3.small EC2 instance used in the main assessment.

| Resource | Allocation | Reason |
|---|---|---|
| vCPU | 2, hot-pluggable to 4 | Matches the t3.small and can grow without a reboot |
| Memory | 2 GiB, balloon-adjustable | Matches production, so the memory budget in `deploy/README.md` applies |
| Root disk | 20G thin qcow2 overlay | Uses space only as data is written, on a shared read-only base image |
| Data disk | 10G, mounted at `/data` | Keeps data separate from the OS, as on EC2 |
| WSL limit | 8 GB, 4 processors | Leaves room for Docker Desktop, which shares the WSL VM |

### Virtualization features used

- Hardware-accelerated KVM with CPU host-passthrough; inside the guest, `systemd-detect-virt` reports `kvm`.
- Paravirtualized virtio devices for the disks, network, memory balloon and random number generator.
- qcow2 copy-on-write overlays (`qemu-img info --backing-chain`).
- Live memory ballooning (`virsh setmem`) and vCPU hot-plug (`virsh setvcpus`).
- A snapshot and revert (`virsh snapshot-create-as` / `virsh snapshot-revert`).
- The QEMU guest agent for IP discovery (`virsh domifaddr --source agent`), and autostart with libvirt.

## Review questions

### Question 1

> What did you use AI for across the tasks? Answer per task, not in general.

The agent only generated boilerplate. I reviewed and adapted the output, and ran all provisioning, commits and deployments myself.

| Task | Covered in | AI usage |
|---|---|---|
| 1. Git setup and application | Stage 1 | Scaffolded the Django app (product list, add, edit, delete and static file handling), the tests and the test data seed file |
| 2. Containerisation | Stage 2 | Generated boilerplate for the `Dockerfile`, `docker-compose.yml`, `.dockerignore` and NGINX configuration |
| 3. Infrastructure provisioning | Stage 3 | Generated boilerplate Terraform for the VPC, subnet, EC2 instance, Elastic IP, security group and IAM roles, plus the cloud-init file the instance runs on first boot |
| 4. S3 deployment package | Stages 3 and 4 | Generated boilerplate Terraform for the S3 buckets and the pipeline step that uploads the deployment bundle |
| 5. Infrastructure as code | Stage 3 | Same work as Task 3: the VM, VPC, subnet, security group and IAM roles for Task 3 are all defined and provisioned with the Terraform above, so Tasks 3 and 5 were done together |
| 6. CI/CD pipeline | Stage 4 | Generated boilerplate for the GitHub Actions pipeline YAML and the deployment scripts it runs on the instance |
| 7. Monitoring and alerting | Stage 5 | Generated boilerplate Prometheus alert rules |
| Bonus. KVM virtual machine | Bonus task | Generated the VM's cloud-init configuration files |

### Question 2

> Which tools did you use? Include any spec-driven development or agent workflow framework, for example Superpowers, GSD, Spec Kit, OpenSpec or BMAD, and describe how the workflow actually ran for you. If you did not use one, tell us how you structured the work instead.

See [Tooling](#tooling).

### Question 3

> Give one example where an AI suggestion improved your work. What did you prompt it with?

During planning I wanted to reuse a deployment design that had worked on an earlier project: a GitLab CI pipeline that packages a deployment bundle, uploads it to S3 and triggers the deploy on EC2 through SSM Run Command. I gave Claude that pipeline's deploy job and asked it to assess the configuration before I adapted it for GitHub Actions.

In the old job, every deploy overwrote the same bundle in S3 and extracted it into the same directory on the instance:

```yaml
- aws s3 cp dist/prod-bundle.tar.gz "s3://$PROD_S3_BUCKET/prod-config/prod-bundle.tar.gz"
# ...
"cd '$DEPLOY_DIR'",
"aws s3 cp s3://'$PROD_S3_BUCKET'/prod-config/prod-bundle.tar.gz .",
"tar -xzf prod-bundle.tar.gz",
```

Each release replaced the one before it on the instance, and rolling back relied on GitLab Environments re-running an older commit's deploy job.

After assessing it, Claude recommended deploying each release into its own folder, named after the commit SHA, with a `current` symlink pointing to the live release. This made rollback simple: before switching, the deploy script on the instance records where `current` points. If the new release fails its health check (up to 60 seconds), the script starts the recorded previous release again and restores its NGINX configuration, and `current` is only moved to the new release once it is healthy. Users get the previous version back while I fix the failed release.

### Question 4

> Give one example where AI output was wrong, incomplete or subtly unsafe, such as an over-broad permission, an open port or a deprecated resource, and how you caught it.

During planning I told the agent to keep the project minimal and compact: create only the roles that are needed, grant only the permissions each role needs and open only the ports that are required. Those limits kept most of the output tight, but one over-broad permission still got through. The instance role included this statement:

```hcl
{
  Sid      = "DecryptParametersViaSsm"
  Effect   = "Allow"
  Action   = "kms:Decrypt"
  Resource = "arn:${local.partition}:kms:${var.aws_region}:${local.account_id}:key/*"
  Condition = {
    StringEquals = { "kms:ViaService" = "ssm.${var.aws_region}.amazonaws.com" }
  }
}
```

It was meant to let the instance read SecureString parameters. Those parameters are encrypted with the AWS-managed `aws/ssm` key, and that key's policy already lets any principal in the account decrypt through SSM, so the statement was not needed. Because it named `key/*`, it also let the instance decrypt, through SSM, with any customer-managed key in the account whose key policy delegates to IAM. The `kms:ViaService` condition made it look scoped, which is why it was easy to miss.

I caught it in a final review of the IAM policies before submitting, going through each statement and checking it against what the role actually does. I removed the statement and confirmed that Session Manager still connected, the instance could still read the `/ims/prod/` parameters and a full pipeline deploy still succeeded.

### Question 5

> Name two decisions you made without AI, and why you trusted your own judgment there.

1. **Instance size.** The AI recommended a `t3.medium` instance. For a demonstration project that size is more than needed and adds cost. I provisioned a `t3.small` instead and added swap to absorb memory spikes during deployment. I also set memory limits on every container so they all fit within the instance's memory, leaving swap as a backup.
2. **Image scanning.** I added a Trivy scan stage. A typical CI/CD pipeline has three stages: test, build and deploy. The scan stage checks that built images contain no embedded secrets and do not use vulnerable base images or dependency versions.

### Question 6

> Point us at one part of your code, configuration or infrastructure you would struggle to defend, and tell us why.

The part I would struggle to defend is how rollback handles database migrations.
The deploy script runs migrate with the new image before it switches containers. If the new release then fails its health check, the script rolls back to the previous release, but that only restores the previous code and NGINX configuration. The database schema stays migrated, so the previous release's code runs against the new schema.

The only safeguard I have is a rule, documented in docs/deployment.md: every migration must still work with the previous release's code (expand, then contract). 

I have not yet worked out how to roll back a migration safely as part of the rollback step: for example, which migration to reverse to, what happens to data written in between, and whether reversing is safer than restoring a backup taken just before the deploy.
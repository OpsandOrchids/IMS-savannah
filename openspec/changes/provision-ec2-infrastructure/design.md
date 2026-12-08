# Design: Provision the EC2 environment

## Context

One AWS account and region, one instance, a monthly budget of a few dollars. Decisions already made: t3.small with swap, Postgres in a container on a dedicated EBS volume, SSM for deploys with SSH as a backup restricted to the admin's IP, Grafana reached only through SSM port forwarding, secrets in SSM Parameter Store, bundles delivered through S3, no domain and no TLS. The bundle and runtime contracts are in `containerise-app/design.md`.

## Goals / Non-Goals

**Goals:**
- `terraform apply` from zero to a host ready for its first deploy, with no manual login.
- Least privilege everywhere: CI has no long-lived keys, instance and CI roles are scoped to exact paths and resources.
- Data survives instance replacement; the instance itself is disposable.

**Non-Goals:**
- Multi-AZ, autoscaling, load balancers, NAT gateways, private subnets.
- Terraform modules or workspaces for multiple environments (only `prod` exists; module boundaries are not worth the indirection yet).
- Configuration management tooling beyond cloud-init (no Ansible).

## Decisions

### D1. Two Terraform roots: `bootstrap` and `terraform`
`infra/bootstrap` (local state, applied once) creates the state bucket. `infra/terraform` uses `backend "s3"` with `use_lockfile = true` (S3-native locking, Terraform 1.10 or later), so no DynamoDB table is needed. *Alternative:* create the state bucket by hand. Rejected: the bucket's own settings (versioning, encryption, public access block) should be code too.

### D2. Network: public subnet only
One VPC (`10.0.0.0/16`), one public subnet, an IGW. The instance has a public IP because it must serve HTTP and reach GHCR, S3 and SSM. *Alternative:* private subnet with NAT plus VPC endpoints. Rejected: a NAT gateway alone costs more than the instance; the security group already limits inbound to 80 and the admin's 22.

### D3. Instance
- Ubuntu 24.04 AMI from a `data "aws_ami"` lookup (Canonical owner `099720109477`), with `lifecycle { ignore_changes = [ami] }` so new AMI releases don't trigger surprise replacement; AMI upgrades are deliberate.
- `metadata_options { http_tokens = "required" }` (IMDSv2), encrypted 20 GB gp3 root volume.
- `user_data_replace_on_change = true`: a cloud-init change replaces the instance, which keeps hosts reproducible instead of hand-patched. This is safe because data lives on the separate volume and the EIP follows the instance.
- No `aws_key_pair`: `var.ssh_public_key` is templated into cloud-init (D5), so SSH access is defined in one place. Trade-off: rotating the key changes user data and therefore replaces the instance, which is acceptable because data and the EIP carry over. The SG allows 22 from `var.admin_cidr` (a `/32`; update it when your ISP address changes). cloud-init cannot control network access, so that stays in Terraform.

### D4. Data volume
`aws_ebs_volume` (10 GB gp3, encrypted, `prevent_destroy`) in the instance's AZ, attached at `/dev/sdf` via `aws_volume_attachment`. On Nitro instances this appears as `/dev/nvme1n1`, so cloud-init locates it through `/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_vol<id-without-dash>` (volume ID templated in) and mounts it by UUID. A DLM lifecycle policy targets the volume's tag for daily snapshots, keeping 7.

### D5. cloud-init bootstrap sequence
```
1. users: default `ubuntu` user + ssh_authorized_keys: [${ssh_public_key}]
   write_files: /etc/ssh/sshd_config.d/10-ims-hardening.conf
     PasswordAuthentication no | KbdInteractiveAuthentication no
     PermitRootLogin no        | AllowUsers ubuntu
   -> sshd -t && systemctl reload ssh
2. packages: ca-certificates, curl, unzip, jq, nginx
3. nginx (host web server):
     rm /etc/nginx/sites-enabled/default
     /etc/nginx/conf.d/00-hardening.conf: server_tokens off
     /etc/nginx/sites-available/ims.conf: placeholder, listen 80 default_server,
       return 503 "not yet deployed"   (same file name deploy.sh overwrites)
     ln -s into sites-enabled ; nginx -t ; systemctl enable --now nginx
4. Docker Engine + compose plugin from Docker's apt repository
   /etc/docker/daemon.json: json-file, max-size 10m, max-file 3
5. AWS CLI v2 from the official zip (the awscli apt package is not in Ubuntu 24.04)
6. swap: fallocate 2G /swapfile, fstab entry, vm.swappiness=10
7. data volume: wait (up to 300s) for the by-id device
   -> if `blkid` finds no filesystem: mkfs.ext4
   -> fstab: UUID=<uuid> /data ext4 defaults,nofail 0 2 ; mount -a
8. mkdir -p /data/postgres /data/prometheus /data/grafana /opt/ims/releases
9. SSM agent: present as a snap on Ubuntu AMIs; ensure it is enabled
```
- SSH comes first, so a failure in a later step can still be diagnosed over SSH. cloud-init's `users`/`ssh_authorized_keys` modules run early in boot, so access is available once boot completes.
- nginx is installed and owned by the host, but its *site* config is owned by the deployment bundle (`containerise-app` D3). cloud-init only lays down the placeholder that the first deploy replaces, so web server changes never require instance replacement.
- Step 7 is the safety-critical one: never run `mkfs` unconditionally.

### D6. Artifacts bucket and IAM

```
                     +---------------- artifacts bucket ----------------+
 GitHub OIDC role -->|  PutObject releases/*      GetObject ssm-logs/*  |
                     |                                                  |
 Instance role ----->|  GetObject releases/*      PutObject ssm-logs/*  |
                     +--------------------------------------------------+
 GitHub OIDC role --> ssm:SendCommand (this instance ARN + AWS-RunShellScript doc ARN)
                      ssm:GetCommandInvocation, ssm:ListCommandInvocations
 Instance role -----> AmazonSSMManagedInstanceCore
                      ssm:GetParametersByPath / GetParameter on parameter/ims/prod/*
                      kms:Decrypt on the aws/ssm key (condition kms:ViaService = ssm.<region>)
```
OIDC trust: `aud = sts.amazonaws.com`, `sub = repo:<owner>/<repo>:environment:production`. Binding to the GitHub environment (not the branch) means only jobs that pass the environment's protection rules can deploy.

### D7. Secrets bootstrap (manual, documented)
The runbook lists the `aws ssm put-parameter --type SecureString` commands for `/ims/prod/{django_secret_key,db_password,grafana_admin_password,ghcr_username,ghcr_token,smtp_username,smtp_password,alert_email}`. Terraform only grants read access to the path. *Alternative:* `aws_ssm_parameter` with values from variables. Rejected: values would be stored in plain text in Terraform state.

### D8. Variables
`aws_region` (default `us-east-1`), `admin_cidr`, `ssh_public_key`, `github_repository` (`owner/repo`), `alert_email`, `budget_limit_usd` (default 15), `instance_type` (default `t3.small`), `data_volume_size_gb` (default 10). An example `terraform.tfvars.example` is committed; the real file is git-ignored.

## Risks / Trade-offs

- [Single AZ, single instance: an AZ outage takes the system down] → Accepted (demo scope); daily snapshots allow restore in another AZ.
- [Admin IP changes break SSH] → `admin_cidr` is one variable; SSM remains the primary access path.
- [Rotating the SSH key replaces the instance] → Data volume and EIP carry over; the runbook warns before applying a key change.
- [Host nginx package updates are not pinned] → Unattended security updates keep it patched; the deploy runs `nginx -t` before every reload.
- [cloud-init failures are silent from Terraform's point of view] → The runbook includes checking `cloud-init status --wait` and `/var/log/cloud-init-output.log` over SSM; the change verification checks every bootstrap guarantee.
- [`prevent_destroy` blocks `terraform destroy` of the whole stack] → Intentional; the runbook documents the explicit teardown step (remove the lifecycle flag or `terraform state rm` the volume after taking a final snapshot).
- [GHCR, S3 and SSM traffic go over the public internet] → TLS-encrypted by those services; VPC endpoints are noted as future work.

## Migration Plan

All steps are run by the project owner from their machine, on the `develop` branch.

1. `infra/bootstrap`: `terraform init && terraform apply` (creates the state bucket).
2. `infra/terraform`: `terraform init` (S3 backend), `terraform apply`.
3. Create the `/ims/prod/*` SecureString parameters (runbook).
4. Copy the Terraform outputs into the GitHub `production` environment variables (change 4).
5. Rollback: `terraform apply` of the previous commit; data is unaffected because the volume is protected.

# Proposal: Provision the EC2 environment with Terraform and cloud-init

## Why

The containerised stack needs a host, and the host must be reproducible, least-privilege and ready to receive deployments without anyone logging in to configure it. Defining it in Terraform and cloud-init makes the environment reviewable, repeatable and disposable (`terraform destroy`).

## What Changes

- `infra/bootstrap/`: a one-time Terraform root creating the encrypted, versioned S3 bucket for Terraform state.
- `infra/terraform/`: the main root (S3 backend with native lockfile):
  - VPC, one public subnet, internet gateway, route table.
  - Security group: port 80 from anywhere, port 22 from the admin's IP only, nothing else inbound.
  - One t3.small Ubuntu 24.04 instance (IMDSv2 required, encrypted root volume) with an Elastic IP.
  - A dedicated encrypted EBS data volume (`prevent_destroy`) with daily snapshots via DLM.
  - An S3 artifacts bucket for deployment bundles (`releases/`) and SSM command logs (`ssm-logs/`).
  - IAM: an instance role (SSM core, read `/ims/prod/*` parameters, read bundles, write logs) and a GitHub OIDC provider plus deploy role scoped to this repo's `production` environment.
  - An AWS Budgets cost alert.
- `infra/cloud-init/user-data.yaml.tftpl`:
  - installs Docker, the Compose plugin and AWS CLI v2
  - **installs nginx as the host web server**, with the default site removed and a placeholder `ims` site that returns 503 until the first deploy installs the real config
  - **configures SSH**: authorises the admin's public key and hardens sshd (key-only, no root login), so the instance is reachable over SSH as soon as it boots
  - creates the swap file, safely mounts the data volume at `/data`, configures Docker log rotation and prepares `/opt/ims`
- A documented bootstrap runbook, including creating the SSM secrets out of band. All Terraform and AWS commands are run by the project owner.

## Capabilities

### New Capabilities
- `cloud-infrastructure`: The AWS resources that make up the environment: network, access controls, compute, storage, artifact storage, identities and cost guardrails.
- `host-bootstrap`: What a freshly booted instance guarantees before any deployment: installed runtime and web server, SSH access, swap, persistent data mount, log rotation and directory layout.

### Modified Capabilities
- None.

## Impact

- New: `infra/bootstrap/`, `infra/terraform/`, `infra/cloud-init/`, `docs/runbook.md`.
- Requires an AWS account and credentials on the admin's machine for `terraform apply`.
- Terraform outputs (instance ID, public IP, artifact bucket, deploy role ARN) become GitHub `production` environment variables in change 4.
- Change 5 adds SES and IAM resources to this Terraform root.

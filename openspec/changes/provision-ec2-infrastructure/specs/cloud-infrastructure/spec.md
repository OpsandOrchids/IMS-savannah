# Spec Delta

## Purpose

Defines the AWS environment that hosts the system (network, access controls, compute, storage, artifact storage and identities) as reproducible infrastructure-as-code with least-privilege access.

## ADDED Requirements

### Requirement: Remote, locked Terraform state
Terraform state SHALL be stored in an encrypted, versioned S3 bucket with state locking, and SHALL NOT be committed to the repository.

#### Scenario: Concurrent apply
- **WHEN** a second `terraform apply` starts while one holds the lock
- **THEN** the second run fails to acquire the lock and makes no changes

### Requirement: Minimal inbound access
The instance's security group SHALL allow inbound TCP 80 from anywhere and TCP 22 only from the configured admin CIDR, and SHALL allow no other inbound traffic.

#### Scenario: SSH from an unknown address
- **WHEN** a host outside the admin CIDR connects to port 22
- **THEN** the connection times out

#### Scenario: Monitoring UI from the internet
- **WHEN** any external host connects to port 3000 or 9090
- **THEN** the connection times out

### Requirement: Hardened compute instance
The environment SHALL run one t3.small Ubuntu 24.04 LTS instance with IMDSv2 required, an encrypted root volume and a static public IP that survives instance replacement. SSH keys SHALL be provisioned through the instance's cloud-init user data, not through an EC2 key pair resource.

#### Scenario: Instance replaced
- **WHEN** the instance is replaced by a Terraform change
- **THEN** the same public IP is attached to the new instance

#### Scenario: SSH key rotated
- **WHEN** the admin's public key variable changes and Terraform is applied
- **THEN** the instance is replaced with the new key authorised, and the data volume and public IP carry over

#### Scenario: IMDSv1 request
- **WHEN** a process on the instance calls the metadata service without a session token
- **THEN** the request is rejected

### Requirement: Durable data volume
Application data SHALL live on a separate encrypted EBS volume that is protected from deletion by Terraform, survives instance replacement, and is snapshotted daily with 7 days retention.

#### Scenario: Instance replacement keeps data
- **WHEN** the instance is replaced
- **THEN** the same data volume is attached to the new instance with its data intact

#### Scenario: Accidental destroy
- **WHEN** a Terraform plan would destroy the data volume
- **THEN** Terraform refuses the plan

### Requirement: Private artifact storage
The environment SHALL provide an S3 bucket for deployment bundles and command logs with public access blocked, server-side encryption, versioning, and expiry of `releases/` and `ssm-logs/` objects after 30 days.

#### Scenario: Anonymous access
- **WHEN** an unauthenticated client requests an object in the bucket
- **THEN** access is denied

### Requirement: Least-privilege instance identity
The instance role SHALL allow only SSM management, reading parameters under `/ims/prod/`, reading objects under `releases/`, and writing objects under `ssm-logs/`.

#### Scenario: Read another parameter path
- **WHEN** the instance requests a parameter outside `/ims/prod/`
- **THEN** access is denied

### Requirement: Keyless CI identity
CI SHALL authenticate to AWS only through GitHub OIDC. The deploy role SHALL trust only this repository's `production` environment and SHALL allow only uploading bundles, reading command logs, and sending and reading SSM commands for this instance with the `AWS-RunShellScript` document.

#### Scenario: Workflow from another repository
- **WHEN** a workflow from a different repository or a non-production job requests the deploy role
- **THEN** AWS refuses to issue credentials

#### Scenario: Command to another instance
- **WHEN** the deploy role sends an SSM command to a different instance
- **THEN** access is denied

### Requirement: Secrets kept out of Terraform
Terraform SHALL NOT create or read secret values. Secrets SHALL be created as SecureString parameters under `/ims/prod/` by a documented manual step.

#### Scenario: State inspection
- **WHEN** the Terraform state file is inspected
- **THEN** it contains no secret values

### Requirement: Cost guardrail
The environment SHALL include a monthly AWS budget that emails the admin when forecast spend exceeds the configured threshold.

#### Scenario: Forecast overrun
- **WHEN** forecast monthly spend exceeds the threshold
- **THEN** the admin email receives a budget alert

### Requirement: Operator outputs
Terraform SHALL output the instance ID, public IP, artifact bucket name, deploy role ARN, a ready-to-run SSM port-forwarding command for Grafana, and the SSH command.

#### Scenario: After apply
- **WHEN** `terraform output` is run after a successful apply
- **THEN** all listed values are printed, and the port-forwarding command works as printed

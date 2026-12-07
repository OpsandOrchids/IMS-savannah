# Tasks

> Tasks marked **[operator]** are run by the project owner: every `terraform` command, every AWS CLI command, SSH/SSM sessions and commits. The implementer writes files only. "Verify" steps in unmarked tasks are also run by the operator. All work happens on the `develop` branch.

## 1. State bootstrap

- [x] 1.1 Write `infra/bootstrap/` (S3 state bucket with versioning, SSE, public access block, `prevent_destroy`)
- [ ] 1.2 [operator] Run `terraform init && terraform apply` in `infra/bootstrap`; verify with `aws s3api get-bucket-versioning` that versioning is enabled
- [x] 1.3 Write `infra/terraform/` providers, required versions (Terraform >= 1.10) and the S3 backend with `use_lockfile = true`
- [ ] 1.4 [operator] Run `terraform init` in `infra/terraform`; verify it succeeds and a `.tflock` object appears in the bucket during a plan

## 2. Network and compute

- [x] 2.1 Write the VPC, public subnet, IGW and route table
- [x] 2.2 Write the security group (80 from `0.0.0.0/0`, 22 from `var.admin_cidr`, all egress)
- [x] 2.3 Write the Ubuntu 24.04 AMI lookup, instance (IMDSv2 required, encrypted gp3 root, `ignore_changes = [ami]`, `user_data_replace_on_change`, user data rendered from the cloud-init template with `ssh_public_key` and the data volume ID) and EIP. No `aws_key_pair`.
- [x] 2.4 Write the encrypted gp3 data volume with `prevent_destroy`, its attachment, and the DLM daily snapshot policy (retain 7)
- [ ] 2.5 [operator] Run `terraform fmt -check`, `terraform validate` and `terraform plan`; verify the plan shows only the expected resources

## 3. Storage and identities

- [x] 3.1 Write the artifacts bucket (public access block, SSE-S3, versioning, 30-day lifecycle on `releases/` and `ssm-logs/`)
- [x] 3.2 Write the instance role and profile (SSM core, scoped Parameter Store read + KMS decrypt, `releases/*` read, `ssm-logs/*` write)
- [x] 3.3 Write the GitHub OIDC provider and deploy role (trust `repo:<owner>/<repo>:environment:production`, scoped S3 and SSM permissions)
- [x] 3.4 Write the monthly budget with an email notification on forecast overrun
- [x] 3.5 Write outputs (instance ID, public IP, bucket, role ARN, SSM port-forward command for Grafana, SSH command) and `terraform.tfvars.example`

## 4. Host bootstrap (cloud-init)

- [x] 4.1 Write the SSH section of `infra/cloud-init/user-data.yaml.tftpl` (`ubuntu` user with `ssh_authorized_keys`, sshd hardening drop-in, `sshd -t` and reload)
- [x] 4.2 Write the nginx section (install, remove the default site, `server_tokens off`, placeholder `ims.conf` returning 503, `nginx -t`, enable)
- [x] 4.3 Write the runtime section (Docker + compose plugin from Docker's repo, daemon log rotation, AWS CLI v2, jq, swap and swappiness, SSM agent enabled)
- [x] 4.4 Write the data volume section (wait for the by-id device, format only if `blkid` finds nothing, UUID fstab entry with `nofail`, create `/data/{postgres,prometheus,grafana}` and `/opt/ims/releases`)

## 5. Apply and verify the environment

- [ ] 5.1 [operator] Run `terraform apply`; then `cloud-init status --wait` over SSM returns `done`
- [ ] 5.2 [operator] Verify SSH: `ssh ubuntu@<eip>` with your key succeeds right after boot; `ssh -o PreferredAuthentications=password` and `ssh root@<eip>` are refused; from another network, port 22 times out
- [ ] 5.3 [operator] Verify nginx: `curl -i http://<eip>/` returns 503 "not yet deployed"; `systemctl is-enabled nginx` prints `enabled`; the `Server` header has no version
- [ ] 5.4 [operator] Verify the runtime: `docker compose version`, `aws --version`, `swapon --show`, `sysctl vm.swappiness` match the spec; a token-less IMDS call returns 401; the instance is online in SSM Fleet Manager
- [ ] 5.5 [operator] Verify IAM scoping: `aws ssm get-parameters-by-path --path /ims/prod/` works from the host and `/other/` is denied; the IAM policy simulator allows `ssm:SendCommand` for the deploy role on this instance and denies a wildcard instance ARN; an anonymous `curl` to an artifacts bucket object returns AccessDenied
- [ ] 5.6 [operator] Verify data volume safety: write a marker file to `/data`, run `terraform apply -replace=aws_instance.app`, confirm the marker survives and the EIP is unchanged; confirm a plan removing the volume is refused
- [ ] 5.7 [operator] Verify the printed SSM port-forward command opens a session (test port 3000 with a temporary `python3 -m http.server 3000` on the host)

## 6. Runbook

- [x] 6.1 Write `docs/runbook.md` covering bootstrap order, the `aws ssm put-parameter` commands for every `/ims/prod/*` secret, updating `admin_cidr`, rotating the SSH key (it replaces the instance), checking cloud-init logs, SSM and SSH access, and safe teardown including the protected volume
- [ ] 6.2 [operator] Follow the runbook to create the `/ims/prod/*` parameters; verify with `aws ssm get-parameters-by-path --path /ims/prod/ --query 'Parameters[].Name'`
- [ ] 6.3 [operator] Commit the change to `develop`

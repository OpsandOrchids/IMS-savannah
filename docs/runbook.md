# Crafty Yarn IMS: Operations runbook

How to create, access, change and tear down the AWS environment. The project owner runs
every command here from their own machine. Terraform lives in `infra/`, cloud-init in
`infra/cloud-init/user-data.yaml.tftpl`. See [architecture.md](architecture.md) for the
overall design.

## Prerequisites

| Tool | Why |
|---|---|
| Terraform 1.10 or later | S3-native state locking (`use_lockfile`) |
| AWS CLI v2, credentials for the target account | `terraform apply`, parameters, SSM sessions |
| [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html) | `aws ssm start-session` (shell and port forwarding) |
| An SSH key pair | Backup access, e.g. `ssh-keygen -t ed25519` |

Set the region once per shell. The AWS CLI reads it from the environment:

```bash
export AWS_REGION=us-east-1
aws sts get-caller-identity          # confirms which account you are about to change
```

> **Git Bash on Windows** rewrites arguments that look like paths (`/ims/prod/...`
> becomes `C:/Program Files/Git/ims/prod/...`). Prefix such commands with
> `MSYS_NO_PATHCONV=1`, as the examples below do, or export it for the session.

## 1. First-time setup (bootstrap order)

### 1.1 State bucket (once per account)

```bash
cd infra/bootstrap
terraform init
terraform apply
terraform output -raw backend_config > ../terraform/backend.hcl
aws s3api get-bucket-versioning --bucket "$(terraform output -raw state_bucket)"   # "Status": "Enabled"
```

The bootstrap root keeps its own state locally in `infra/bootstrap/terraform.tfstate`
(git-ignored). If you lose it, nothing breaks: re-import the bucket with
`terraform import aws_s3_bucket.state <bucket>` before changing that root again.

### 1.2 Main stack

```bash
cd ../terraform
cp terraform.tfvars.example terraform.tfvars      # fill in admin_cidr, ssh_public_key, ...
terraform init -backend-config=backend.hcl
terraform fmt -check && terraform validate
terraform plan -out=tfplan
terraform apply tfplan
terraform output
```

- `admin_cidr`: your current public IP plus `/32` (`curl https://checkip.amazonaws.com`).
- `ssh_public_key`: the contents of your `.pub` file, on one line.
- `github_repository`: `owner/repo` exactly as GitHub shows it.
- `create_github_oidc_provider = false` if the account already has an OIDC provider for
  `token.actions.githubusercontent.com` (`aws iam list-open-id-connect-providers`).
- Confirm the AWS Budgets subscription email if one arrives.

### 1.3 Wait for the host bootstrap

cloud-init takes a few minutes after `apply` returns. From `infra/terraform`:

```bash
# Over SSM (primary)
$(terraform output -raw ssm_shell_command)
sudo cloud-init status --wait --long      # expect: status: done
# or over SSH (backup)
$(terraform output -raw ssh_command)
```

Then check the placeholder site: `curl -i "$(terraform output -raw app_url)"` should
return `503` with `not yet deployed`.

### 1.4 Create the secrets in Parameter Store

Terraform never creates or reads secret values (they would be stored in plain text in
the state). Create them as `SecureString` parameters under `/ims/prod/`. The instance
role can read only this path.

| Parameter | Value | Used by |
|---|---|---|
| `/ims/prod/django_secret_key` | random, 64 hex characters | app (change 4 renders `.env`) |
| `/ims/prod/db_password` | random, 64 hex characters | db and app |
| `/ims/prod/grafana_admin_password` | random | Grafana (change 5) |
| `/ims/prod/ghcr_username` | your GitHub username | `docker login ghcr.io` on the host |
| `/ims/prod/ghcr_token` | GitHub PAT (classic) with only `read:packages` | `docker login ghcr.io` on the host |
| `/ims/prod/alert_email` | the alert address | Alertmanager (change 5) |
| `/ims/prod/smtp_username`, `/ims/prod/smtp_password` | SES SMTP credentials | Alertmanager; created in §1.6 |

```bash
put_param() {   # usage: put_param <name> <value>
  MSYS_NO_PATHCONV=1 aws ssm put-parameter --name "/ims/prod/$1" --type SecureString \
    --overwrite --value="$2" >/dev/null && echo "stored /ims/prod/$1"
}

put_param django_secret_key      "$(openssl rand -hex 32)"
put_param db_password            "$(openssl rand -hex 32)"
put_param grafana_admin_password "$(openssl rand -hex 16)"
put_param ghcr_username          "your-github-username"
read -rsp "GHCR token: " GHCR_TOKEN && echo && put_param ghcr_token "$GHCR_TOKEN" && unset GHCR_TOKEN
put_param alert_email            "you@example.com"

# Names only; values stay encrypted
MSYS_NO_PATHCONV=1 aws ssm get-parameters-by-path --path /ims/prod/ --query 'Parameters[].Name'
```

- `--value=` (with `=`) stops the CLI from reading a value that starts with `-` as an
  option. `read -rs` keeps the token out of your shell history.
- **`db_password` is fixed once the database exists.** PostgreSQL stores it when it
  first initialises `/data/postgres`. To rotate it later, change it inside the database
  first (`ALTER USER ims PASSWORD '...'`), then update the parameter and redeploy.
- Read a value back only when needed:
  `MSYS_NO_PATHCONV=1 aws ssm get-parameter --name /ims/prod/ghcr_username --with-decryption --query Parameter.Value --output text`.

### 1.5 Hand the outputs to the pipeline (change 4)

| Terraform output | `production` environment variable (GitHub) |
|---|---|
| `aws_region` | `AWS_REGION` |
| `instance_id` | `EC2_INSTANCE_ID` |
| `artifacts_bucket` | `ARTIFACT_BUCKET` |
| `deploy_role_arn` | `AWS_DEPLOY_ROLE_ARN` |

These four are all the pipeline reads. `public_ip` is **not** a GitHub variable:
`deploy.sh` reads the instance's public IP from instance metadata on every deploy and
puts it into `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`. You use
`public_ip` yourself to open the app and for the `curl` checks after a deploy.

### 1.6 SES alert email (change 5)

Alertmanager sends email through Amazon SES SMTP on port 587 as the IAM user
`ims-alertmanager-smtp`. That user may only send from `alert_email`. Terraform creates
the user and the SES identity but never its access key, which would otherwise be
stored in the state.

1. **Verify the address.** `terraform apply` creates the SES identity, and AWS sends a
   verification email to `alert_email`. Click the link, then check:
   ```bash
   aws sesv2 get-email-identity --email-identity you@example.com \
     --query '[VerifiedForSendingStatus,VerificationStatus]'      # [true, "SUCCESS"]
   ```
   While the account is in the SES sandbox, mail can only go to verified addresses.
   Alerts are sent from and to this one address, so the sandbox is enough.
2. **Create the SMTP credentials** (Git Bash, from `infra/terraform`; `put_param` is
   defined in §1.4). The secret key goes straight into the password derivation and
   is never printed:
   ```bash
   SMTP_USER=$(terraform output -raw alertmanager_smtp_user | tr -d '\r')
   REGION=$(terraform output -raw aws_region | tr -d '\r')
   read -r KEY_ID KEY_SECRET < <(aws iam create-access-key --user-name "$SMTP_USER" \
     --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text | tr -d '\r')
   put_param smtp_username "$KEY_ID"
   put_param smtp_password "$(printf '%s' "$KEY_SECRET" | python ../scripts/ses-smtp-password.py "$REGION")"
   unset KEY_ID KEY_SECRET
   ```
   The SMTP username is the access key ID; the password is derived from the secret
   key for one region. `alert_email` (§1.4) must hold the verified address.
3. **Check that SES accepts them**, from an SSM session on the host (it sends one
   email to the alert address):
   ```bash
   sudo python3 - us-east-1 <<'PY'
   import smtplib, subprocess, sys
   from email.message import EmailMessage
   region = sys.argv[1]
   def param(name):
       return subprocess.check_output(["aws", "ssm", "get-parameter", "--region", region,
           "--name", f"/ims/prod/{name}", "--with-decryption",
           "--query", "Parameter.Value", "--output", "text"], text=True).strip()
   to = param("alert_email")
   msg = EmailMessage()
   msg["From"], msg["To"], msg["Subject"] = to, to, "IMS: SES SMTP check"
   msg.set_content("SES accepted the Alertmanager credentials.")
   with smtplib.SMTP(f"email-smtp.{region}.amazonaws.com", 587, timeout=20) as s:
       s.starttls()
       s.login(param("smtp_username"), param("smtp_password"))
       s.send_message(msg)
   print("sent to", to)
   PY
   ```
   Replace `us-east-1` with your region. `535 Authentication Credentials Invalid`
   means the password was derived for another region or from the wrong key.

**Rotating the SMTP credentials:** create a new key as in step 2, store both
parameters, redeploy (re-run the latest pipeline deploy), confirm a test alert
arrives (docs/monitoring.md), then delete the old key with
`aws iam delete-access-key --user-name ims-alertmanager-smtp --access-key-id <old id>`.
An IAM user can have at most two keys.

## 2. Access

| Path | Command (from `infra/terraform`) | Notes |
|---|---|---|
| SSM shell (primary) | `$(terraform output -raw ssm_shell_command)` | No inbound port; IAM-authorised and logged |
| SSH (backup) | `$(terraform output -raw ssh_command)` | Only from `admin_cidr`, key only, user `ubuntu` |
| Grafana | `eval "$(terraform output -raw grafana_port_forward_command)"`, then http://localhost:3000 | Port 3000 is bound to the host's loopback and never opened in the security group; login in [monitoring.md](monitoring.md#access-ssm-port-forwarding) |
| Prometheus | `eval "$(terraform output -raw prometheus_port_forward_command)"`, then http://localhost:9090 | Loopback only, like Grafana |

Your IAM identity needs `ssm:StartSession` on the instance and on the
`AWS-StartPortForwardingSession` document (an administrator already has both).

## 3. Routine changes

### Your IP address changed (SSH times out)

Update `admin_cidr` in `terraform.tfvars`, then `terraform apply`. Only the
security-group rule changes. SSM keeps working in the meantime.

### Rotating the SSH key

Changing `ssh_public_key` changes the user data, so **the instance is replaced**:

- **Kept:** the data volume (database, metrics, dashboards) and the Elastic IP.
- **Lost:** `/opt/ims/releases` and the running containers, because they live on the
  root volume. The new host boots with the 503 placeholder until a deploy runs.

Steps:
1. Run `terraform plan` and confirm `aws_instance.app` is replaced, while
   `aws_ebs_volume.data` and `aws_eip.app` are unchanged.
2. Run `terraform apply`. The `aws_instance.app` ID changes, so update the
   `EC2_INSTANCE_ID` variable in GitHub.
3. Redeploy the current release (change 4's rollback workflow with the current SHA, or
   re-run the last deploy).
4. Remove the old host key: `ssh-keygen -R <public_ip>`.

The same applies to any edit of `infra/cloud-init/user-data.yaml.tftpl`, and to a
deliberate AMI upgrade with `terraform apply -replace=aws_instance.app`.

### Checking the bootstrap (cloud-init) on the host

```bash
sudo cloud-init status --long                         # status: done | error
sudo grep ims-bootstrap /var/log/cloud-init-output.log  # one line per bootstrap step
sudo tail -n 100 /var/log/cloud-init-output.log         # the failing command, if any
sudo cloud-init schema --system                       # validates the rendered user data
```

`bootstrap.sh` is idempotent. After fixing a transient problem (for example a download
that failed), re-run it with `sudo /opt/ims/bootstrap/bootstrap.sh`. A real fix belongs
in the template and replaces the instance.

### Host checks

```bash
docker compose version && aws --version && jq --version
swapon --show && sysctl vm.swappiness              # 2G /swapfile, 10
findmnt /data && ls /data                          # ext4 by UUID; postgres prometheus grafana
systemctl is-enabled nginx && curl -sI localhost | grep -i '^server'   # enabled; "nginx", no version
curl -s -o /dev/null -w '%{http_code}\n' http://169.254.169.254/latest/meta-data/   # 401: IMDSv1 refused
```

## 4. Restoring the data volume from a snapshot

DLM takes a snapshot at 03:00 UTC every day and keeps 7. To restore:

1. Find the snapshot:
   `aws ec2 describe-snapshots --owner-ids self --filters Name=tag:Name,Values=ims-data`.
2. Stop the stack on the host (`cd /opt/ims/current && docker compose down`, change 4
   layout), then detach the current volume. Keep it until the restore is verified.
3. Create a volume from the snapshot in the same AZ, then point Terraform at it with
   `terraform state rm aws_ebs_volume.data` and
   `terraform import aws_ebs_volume.data <new-volume-id>`. Add the
   `Snapshot = ims-data-daily` tag if it is missing.
4. Run `terraform apply -replace=aws_instance.app`. The new host mounts the restored
   volume without formatting it, because it already has a filesystem. Then redeploy.

## 5. Teardown

The data volume has `prevent_destroy`, so `terraform destroy` refuses to run. That is
intentional. To tear down:

1. Take a final snapshot:
   `aws ec2 create-snapshot --volume-id "$(terraform output -raw data_volume_id)" --description "ims final"`.
2. Choose what happens to the volume:
   - **Keep it:** `terraform state rm aws_ebs_volume.data`. It stays in the account
     (and is billed) after the destroy.
   - **Delete it:** set `prevent_destroy = false` in `infra/terraform/storage.tf`
     (do not commit that change).
3. Run `terraform destroy` in `infra/terraform`. The artifacts bucket is emptied
   automatically (`force_destroy`).
4. Delete the secrets:
   `MSYS_NO_PATHCONV=1 aws ssm get-parameters-by-path --path /ims/prod/ --query 'Parameters[].Name' --output text | xargs -n 10 env MSYS_NO_PATHCONV=1 aws ssm delete-parameters --names`.
5. Delete the DLM snapshots you no longer need. Deleting the policy does not delete them.
6. Optionally remove the state bucket: it also has `prevent_destroy`. Empty all object
   versions, then delete the bucket in the console. It costs cents per month to keep.

variable "aws_region" {
  description = "AWS region for every resource in this root."
  type        = string
  default     = "us-east-1"
}

variable "availability_zone" {
  description = "AZ for the subnet, instance and data volume. Defaults to the region's first AZ. Changing it later would move the data volume, which prevent_destroy refuses."
  type        = string
  default     = null
}

variable "admin_cidr" {
  description = "The admin's public IP as a /32. The only source allowed to reach SSH (port 22)."
  type        = string

  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && endswith(var.admin_cidr, "/32")
    error_message = "admin_cidr must be a single IPv4 address in CIDR form, e.g. 203.0.113.10/32."
  }
}

variable "ssh_public_key" {
  description = "The admin's SSH public key, authorised for the ubuntu user through cloud-init. Changing it replaces the instance (data volume and EIP carry over)."
  type        = string

  validation {
    condition     = can(regex("^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/=]+", var.ssh_public_key))
    error_message = "ssh_public_key must be an OpenSSH public key line (ssh-ed25519, ssh-rsa or ecdsa)."
  }
}

variable "github_repository" {
  description = "GitHub repository allowed to deploy, as owner/repo, with the exact case GitHub shows."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "github_repository must look like owner/repo."
  }
}

variable "github_owner_id" {
  description = "Numeric ID of the repository owner. Set it (with github_repository_id) when GitHub's OIDC subject has the form repo:owner@<id>/repo@<id>:..., as CloudTrail shows for a refused AssumeRoleWithWebIdentity. Empty: subject without IDs."
  type        = string
  default     = ""

  validation {
    condition     = can(regex("^[0-9]*$", var.github_owner_id))
    error_message = "github_owner_id must be the numeric ID (or empty)."
  }
}

variable "github_repository_id" {
  description = "Numeric ID of the repository; see github_owner_id."
  type        = string
  default     = ""

  validation {
    condition     = can(regex("^[0-9]*$", var.github_repository_id))
    error_message = "github_repository_id must be the numeric ID (or empty)."
  }
}

variable "create_github_oidc_provider" {
  description = "Create the GitHub Actions OIDC provider. Set false if the account already has one for token.actions.githubusercontent.com."
  type        = bool
  default     = true
}

variable "alert_email" {
  description = "Email address for the budget alert and monitoring alerts; verified as the SES sender and recipient."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be an email address."
  }
}

variable "budget_limit_usd" {
  description = "Monthly cost budget in USD; an email is sent when forecast spend exceeds it."
  type        = number
  default     = 15
}

variable "instance_type" {
  description = "EC2 instance type. Must be x86_64 (the AMI lookup is amd64). The memory budget assumes 2 GB."
  type        = string
  default     = "t3.small"
}

variable "root_volume_size_gb" {
  description = "Root volume size (OS, Docker images, logs)."
  type        = number
  default     = 20
}

variable "data_volume_size_gb" {
  description = "Size of the persistent data volume mounted at /data."
  type        = number
  default     = 10
}

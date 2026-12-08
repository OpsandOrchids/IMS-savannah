terraform {
  # 1.10+ for S3-native state locking (use_lockfile).
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Partial configuration: bucket and region come from backend.hcl (git-ignored),
  # created from the bootstrap root's `backend_config` output:
  #   terraform init -backend-config=backend.hcl
  backend "s3" {
    key          = "ims/prod/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

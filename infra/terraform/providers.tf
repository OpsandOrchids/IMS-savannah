provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "crafty-yarn-ims"
      Environment = "prod"
      ManagedBy   = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  name       = "ims"
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
}

terraform {
  required_version = "~> 1.17.3"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.75.0"
    }
  }

  # The bucket and key come from "bootstrap" in the same account: terraform init -backend-config=backend.hcl
  backend "s3" {
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  # Refuses to run with credentials for any other account.
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      Project     = "benems"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

# The state bucket of one account. Run once per account; its own state stays on the operator's machine and
# can be recreated by importing the bucket and key.

locals {
  name = "benems-${var.environment}-${var.account_purpose}-state-${var.account_id}"
}

resource "aws_kms_key" "state" {
  description             = "Terraform state"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AccountAdministration"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${var.account_id}:root" }
      Action    = "kms:*"
      Resource  = "*"
    }]
  })
}

resource "aws_kms_alias" "state" {
  name          = "alias/benems-${var.environment}-state"
  target_key_id = aws_kms_key.state.key_id
}

module "state" {
  source = "../modules/private_bucket"

  name                   = local.name
  kms_key_arn            = aws_kms_key.state.arn
  previous_versions_days = 365
}

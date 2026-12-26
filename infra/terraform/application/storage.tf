module "logs" {
  source = "../modules/private_bucket"

  name              = local.bucket_names.logs
  expire_after_days = 400

  statements = [
    {
      Sid       = "LoadBalancerWritesAccessLogs"
      Effect    = "Allow"
      Principal = { Service = "logdelivery.elasticloadbalancing.amazonaws.com" }
      Action    = "s3:PutObject"
      Resource  = "arn:aws:s3:::${local.bucket_names.logs}/load-balancer/AWSLogs/${var.account_id}/*"
      Condition = {
        ArnLike = { "aws:SourceArn" = "arn:aws:elasticloadbalancing:${var.region}:${var.account_id}:loadbalancer/*" }
      }
    },
    {
      Sid       = "StorageServiceWritesAccessLogs"
      Effect    = "Allow"
      Principal = { Service = "logging.s3.amazonaws.com" }
      Action    = "s3:PutObject"
      Resource  = "arn:aws:s3:::${local.bucket_names.logs}/access/*"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
    },
  ]
}

locals {
  file_buckets = {
    # Uploads wait here for scanning; nothing is ever served from it.
    quarantine = { expire_after_days = 7, previous_versions_days = 1, writers = ["web"], kms_key = "files" }
    clean      = { expire_after_days = null, previous_versions_days = 30, writers = ["documents"], kms_key = "files" }
    exports    = { expire_after_days = 2, previous_versions_days = 1, writers = ["documents"], kms_key = "files" }

    # Files of encrypted conversations. Neither scanned nor readable here, so nothing may take one for a checked file.
    # The server removes each when its message expires, unless a legal hold keeps it.
    e2ee = { expire_after_days = null, previous_versions_days = 7, writers = ["web"], kms_key = "files" }

    # Files of safeguarding reports, readable, and the archives handed to an authority.
    safeguarding_evidence = {
      expire_after_days = null, previous_versions_days = 7, writers = ["documents"], kms_key = "safeguarding"
    }
  }
}

module "files" {
  source   = "../modules/private_bucket"
  for_each = local.file_buckets

  name                   = local.bucket_names[each.key]
  kms_key_arn            = aws_kms_key.this[each.value.kms_key].arn
  expire_after_days      = each.value.expire_after_days
  previous_versions_days = each.value.previous_versions_days
  access_log_bucket      = module.logs.name

  # Holds for every identity, administrators included, so a wrong role policy alone cannot let an unscanned
  # file into the clean bucket.
  statements = [{
    Sid       = "OnlyItsWriterMayWrite"
    Effect    = "Deny"
    Principal = "*"
    Action    = "s3:PutObject"
    Resource  = "arn:aws:s3:::${local.bucket_names[each.key]}/*"
    Condition = { ArnNotEquals = { "aws:PrincipalArn" = [for role in each.value.writers : local.role_arn[role]] } }
  }]
}

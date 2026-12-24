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
    quarantine = { expire_after_days = 7, previous_versions_days = 1, writers = ["web"] }
    clean      = { expire_after_days = null, previous_versions_days = 30, writers = ["documents"] }
    exports    = { expire_after_days = 2, previous_versions_days = 1, writers = ["documents"] }
  }
}

module "files" {
  source   = "../modules/private_bucket"
  for_each = local.file_buckets

  name                   = local.bucket_names[each.key]
  kms_key_arn            = aws_kms_key.this["files"].arn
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

locals {
  # Reading lets a repeated write confirm that the stored bytes are the same.
  shared_statements = {
    for purpose, access in {
      audit = {
        bucket  = local.audit_bucket
        prefix  = "audit/v1/"
        writers = local.audit_writers
        readers = local.audit_writers
        # Each batch names its own lock. Restore controls get theirs from the bucket.
        write = ["s3:PutObject", "s3:PutObjectRetention"]
      }
      controls = {
        bucket  = local.control_bucket
        prefix  = "restore-controls/v1/"
        writers = local.control_writers
        readers = local.control_readers
        write   = ["s3:PutObject"]
      }
      } : purpose => [
      {
        Sid       = "ApplicationWrites"
        Effect    = "Allow"
        Principal = { AWS = local.application_root }
        Action    = access.write
        Resource  = "arn:aws:s3:::${access.bucket}/${access.prefix}*"
        Condition = { ArnEquals = { "aws:PrincipalArn" = access.writers } }
      },
      {
        Sid       = "ApplicationReads"
        Effect    = "Allow"
        Principal = { AWS = local.application_root }
        Action    = "s3:GetObject"
        Resource  = "arn:aws:s3:::${access.bucket}/${access.prefix}*"
        Condition = { ArnEquals = { "aws:PrincipalArn" = access.readers } }
      },
      {
        Sid       = "ApplicationLists"
        Effect    = "Allow"
        Principal = { AWS = local.application_root }
        Action    = "s3:ListBucket"
        Resource  = "arn:aws:s3:::${access.bucket}"
        Condition = {
          ArnEquals  = { "aws:PrincipalArn" = access.readers }
          StringLike = { "s3:prefix" = "${access.prefix}*" }
        }
      },
      {
        Sid       = "RefuseReplacingAnObject"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "arn:aws:s3:::${access.bucket}/*"
        Condition = { Null = { "s3:if-none-match" = "true" } }
      },
    ]
  }
}

module "access_logs" {
  source = "../modules/private_bucket"

  name              = local.access_logs_name
  expire_after_days = 400

  statements = [{
    Sid       = "StorageServiceWritesAccessLogs"
    Effect    = "Allow"
    Principal = { Service = "logging.s3.amazonaws.com" }
    Action    = "s3:PutObject"
    Resource  = "arn:aws:s3:::${local.access_logs_name}/access/*"
    Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
  }]
}

# Compliance mode: once a batch is written, no person and no account owner can delete it or shorten its
# lock before it ends. Never point a test environment at this bucket.
module "audit_worm" {
  source = "../modules/private_bucket"

  name              = local.audit_bucket
  kms_key_arn       = aws_kms_key.storage["audit-batches"].arn
  object_lock       = { mode = "COMPLIANCE", days = var.audit_retention_days }
  access_log_bucket = module.access_logs.name

  statements = concat(local.shared_statements.audit, [
    {
      Sid       = "RefuseAWeakerLock"
      Effect    = "Deny"
      Principal = "*"
      Action    = ["s3:PutObject", "s3:PutObjectRetention"]
      Resource  = "arn:aws:s3:::${local.audit_bucket}/*"
      Condition = {
        NumericLessThanIfExists = { "s3:object-lock-remaining-retention-days" = var.audit_retention_days - 7 }
      }
    },
    {
      Sid       = "RefuseGovernanceMode"
      Effect    = "Deny"
      Principal = "*"
      Action    = ["s3:PutObject", "s3:PutObjectRetention"]
      Resource  = "arn:aws:s3:::${local.audit_bucket}/*"
      Condition = { StringNotEqualsIfExists = { "s3:object-lock-mode" = "COMPLIANCE" } }
    },
  ])
}

# Every revocation, hold and erasure since the last backup, replayed after a restore.
module "restore_controls" {
  source = "../modules/private_bucket"

  name              = local.control_bucket
  kms_key_arn       = aws_kms_key.storage["restore-controls"].arn
  object_lock       = { mode = "GOVERNANCE", days = var.restore_control_lock_days }
  access_log_bucket = module.access_logs.name
  statements        = local.shared_statements.controls
}

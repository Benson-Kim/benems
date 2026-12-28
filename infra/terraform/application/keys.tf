locals {
  key_administration = {
    Sid       = "AccountAdministration"
    Effect    = "Allow"
    Principal = { AWS = local.account_root }
    Action    = "kms:*"
    Resource  = "*"
  }
  use_key = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]

  # The documentation does not say which of the two makes the calls for a copy of a database snapshot.
  through_backups = ["backup.${var.region}.amazonaws.com", "rds.${var.region}.amazonaws.com"]

  key_statements = merge({
    # Copies of the database are encrypted again in the audit account, which must be able to read them. Only the
    # backup and database services may do so, so nobody in that account can use this key directly. The data key
    # permission is on the documented list for sharing an encrypted snapshot.
    database = [
      {
        Sid       = "BackupAccountReadsSnapshots"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${var.audit.account_id}:root" }
        Action    = ["kms:Decrypt", "kms:DescribeKey", "kms:GenerateDataKey*", "kms:ReEncrypt*"]
        Resource  = "*"
        Condition = { StringEquals = { "kms:ViaService" = local.through_backups } }
      },
      {
        Sid       = "BackupAccountGrantsForSnapshots"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${var.audit.account_id}:root" }
        Action    = ["kms:CreateGrant", "kms:ListGrants", "kms:RevokeGrant"]
        Resource  = "*"
        Condition = {
          Bool         = { "kms:GrantIsForAWSResource" = "true" }
          StringEquals = { "kms:ViaService" = local.through_backups }
        }
      },
    ]
    files = []
    # Apart from the other files, so that a right to read those opens none of the evidence.
    safeguarding = []
    operations = [
      {
        Sid       = "LogGroups"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = local.use_key
        Resource  = "*"
        Condition = {
          ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${var.account_id}:log-group:*" }
        }
      },
      {
        Sid       = "ServicesPublishAlerts"
        Effect    = "Allow"
        Principal = { Service = local.alert_publishers }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
      },
      {
        # The notification service does not support a source condition for event rules on an encrypted topic.
        Sid       = "EventRulesPublishAlerts"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
      },
    ]
    # Apart from every other file, so that a right to read those opens no recording.
  }, { for purpose in local.recording_purposes : "recordings" => [] })
}

resource "aws_kms_key" "this" {
  for_each = local.key_statements

  description             = "${local.name} ${each.key}"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = concat([local.key_administration], each.value)
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_kms_alias" "this" {
  for_each = local.key_statements

  name          = "alias/${local.name}-${each.key}"
  target_key_id = aws_kms_key.this[each.key].key_id
}

# Signs what is handed to an authority, so that anyone can prove later that nothing in it was changed. The private key
# never leaves the key service.
resource "aws_kms_key" "referral_signing" {
  description              = "${local.name} signs safeguarding referrals"
  key_usage                = "SIGN_VERIFY"
  customer_master_key_spec = "ECC_NIST_P256"
  deletion_window_in_days  = 30

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [local.key_administration]
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_kms_alias" "referral_signing" {
  name          = "alias/${local.name}-referral-signing"
  target_key_id = aws_kms_key.referral_signing.key_id
}

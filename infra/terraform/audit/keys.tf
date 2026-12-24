# Signs audit batches. It lives here so that nobody in the application account can manage it, and the
# private key never leaves the key service.
resource "aws_kms_key" "audit_signing" {
  description              = "Signs audit batches"
  key_usage                = "SIGN_VERIFY"
  customer_master_key_spec = "ECC_NIST_P256"
  deletion_window_in_days  = 30

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.account_administration,
      {
        Sid       = "ApplicationSignsBatches"
        Effect    = "Allow"
        Principal = { AWS = local.application_root }
        Action    = ["kms:Sign", "kms:GetPublicKey"]
        Resource  = "*"
        Condition = { ArnEquals = { "aws:PrincipalArn" = local.audit_writers } }
      },
    ]
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_kms_alias" "audit_signing" {
  name          = "alias/${local.name}-audit-signing"
  target_key_id = aws_kms_key.audit_signing.key_id
}

# One key for each kind of data, so a permission on one opens nothing else.
locals {
  through_storage = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" }
  through_backups = { "kms:ViaService" = ["backup.${var.region}.amazonaws.com", "rds.${var.region}.amazonaws.com"] }

  # Named in a condition instead of as the principal: a key policy that names a role is refused until the role
  # exists, and the service creates this one on its first use.
  backup_service_role = {
    "aws:PrincipalArn" = "arn:aws:iam::${var.account_id}:role/aws-service-role/backup.amazonaws.com/AWSServiceRoleForBackup"
  }

  storage_keys = {
    audit-batches = {
      description = "Encrypts audit batches"
      statements = [{
        Sid       = "ApplicationWritesThroughStorage"
        Effect    = "Allow"
        Principal = { AWS = local.application_root }
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = "*"
        Condition = { ArnEquals = { "aws:PrincipalArn" = local.audit_writers }, StringEquals = local.through_storage }
      }]
    }

    restore-controls = {
      description = "Encrypts restore controls"
      statements = [
        {
          Sid       = "ApplicationWritesThroughStorage"
          Effect    = "Allow"
          Principal = { AWS = local.application_root }
          Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
          Resource  = "*"
          Condition = { ArnEquals = { "aws:PrincipalArn" = local.control_writers }, StringEquals = local.through_storage }
        },
        {
          Sid       = "ApplicationReadsThroughStorage"
          Effect    = "Allow"
          Principal = { AWS = local.application_root }
          Action    = "kms:Decrypt"
          Resource  = "*"
          Condition = { ArnEquals = { "aws:PrincipalArn" = local.control_readers }, StringEquals = local.through_storage }
        },
      ]
    }

    # The backup service encrypts each copy again with this key. Nothing in the application account may use it,
    # except while a copy is on its way back.
    database-copies = {
      description = "Encrypts database copies"
      statements = concat([for s in local.copies_return : s if var.return_copies_to_application], [
        {
          Sid       = "BackupServiceEncryptsCopies"
          Effect    = "Allow"
          Principal = { AWS = "arn:aws:iam::${var.account_id}:root" }
          Action    = ["kms:Decrypt", "kms:DescribeKey", "kms:Encrypt", "kms:GenerateDataKey*", "kms:ReEncrypt*"]
          Resource  = "*"
          Condition = { ArnEquals = local.backup_service_role, StringEquals = local.through_backups }
        },
        {
          Sid       = "BackupServiceGrantsForCopies"
          Effect    = "Allow"
          Principal = { AWS = "arn:aws:iam::${var.account_id}:root" }
          Action    = ["kms:CreateGrant", "kms:ListGrants", "kms:RevokeGrant"]
          Resource  = "*"
          Condition = {
            ArnEquals    = local.backup_service_role
            StringEquals = local.through_backups
            Bool         = { "kms:GrantIsForAWSResource" = "true" }
          }
        },
      ])
    }
  }

  # The application account must be able to read a copy that is sent back to it, and only the backup and database
  # services may do so on its behalf.
  copies_return = [
    {
      Sid       = "ApplicationAccountReadsReturnedCopies"
      Effect    = "Allow"
      Principal = { AWS = local.application_root }
      Action    = ["kms:Decrypt", "kms:DescribeKey", "kms:GenerateDataKey*", "kms:ReEncrypt*"]
      Resource  = "*"
      Condition = { StringEquals = local.through_backups }
    },
    {
      Sid       = "ApplicationAccountGrantsForReturnedCopies"
      Effect    = "Allow"
      Principal = { AWS = local.application_root }
      Action    = ["kms:CreateGrant", "kms:ListGrants", "kms:RevokeGrant"]
      Resource  = "*"
      Condition = {
        StringEquals = local.through_backups
        Bool         = { "kms:GrantIsForAWSResource" = "true" }
      }
    },
  ]
}

resource "aws_kms_key" "storage" {
  for_each = local.storage_keys

  description             = each.value.description
  enable_key_rotation     = true
  deletion_window_in_days = 30

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = concat([local.account_administration], each.value.statements)
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_kms_alias" "storage" {
  for_each = local.storage_keys

  name          = "alias/${local.name}-${each.key}"
  target_key_id = aws_kms_key.storage[each.key].key_id
}

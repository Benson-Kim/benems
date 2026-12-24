# Receives daily copies of the database. Copying between accounts needs both in one organization, with
# cross-account backup switched on in its management account.
resource "aws_backup_vault" "database" {
  name        = "${local.name}-database-copies"
  kms_key_arn = aws_kms_key.storage["database-copies"].arn
}

resource "aws_backup_vault_policy" "database" {
  backup_vault_name = aws_backup_vault.database.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "ApplicationAccountCopiesIn"
      Effect    = "Allow"
      Principal = { AWS = local.application_root }
      Action    = "backup:CopyIntoBackupVault"
      Resource  = aws_backup_vault.database.arn
      Condition = { ArnEquals = { "aws:PrincipalArn" = local.backup_writers } }
    }]
  })
}

# Compliance mode. For three days after it is first applied, the shortest time the service accepts, the lock can
# still be changed or removed. After that nobody can: not this account's owner and not the cloud provider.
resource "aws_backup_vault_lock_configuration" "database" {
  backup_vault_name   = aws_backup_vault.database.name
  min_retention_days  = var.backup_retention_days
  changeable_for_days = 3
}

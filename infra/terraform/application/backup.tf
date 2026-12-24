# Automated backups restore any moment of the last days in this account. This plan adds a daily copy in the
# audit account, which survives the loss of this one.
resource "aws_backup_vault" "database" {
  name        = "${local.name}-database"
  kms_key_arn = aws_kms_key.this["database"].arn
}

resource "aws_backup_plan" "database" {
  name = "${local.name}-database"

  rule {
    rule_name         = "daily"
    target_vault_name = aws_backup_vault.database.name
    schedule          = "cron(0 3 * * ? *)"
    start_window      = 60
    completion_window = 300

    lifecycle {
      delete_after = 7
    }

    copy_action {
      destination_vault_arn = var.audit.vault_arn

      lifecycle {
        delete_after = var.backup_retention_days
      }
    }
  }
}

resource "aws_backup_selection" "database" {
  name         = "database"
  plan_id      = aws_backup_plan.database.id
  iam_role_arn = aws_iam_role.service["backup"].arn
  resources    = [aws_db_instance.this.arn]
}

resource "aws_backup_vault_notifications" "database" {
  backup_vault_name   = aws_backup_vault.database.name
  sns_topic_arn       = aws_sns_topic.alerts.arn
  backup_vault_events = ["BACKUP_JOB_FAILED", "COPY_JOB_FAILED"]
}

# A copy cannot be restored from another account: it has to come back into this vault first.
resource "aws_backup_vault_policy" "database" {
  backup_vault_name = aws_backup_vault.database.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AuditAccountReturnsCopies"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${var.audit.account_id}:root" }
      Action    = "backup:CopyIntoBackupVault"
      Resource  = aws_backup_vault.database.arn
    }]
  })
}

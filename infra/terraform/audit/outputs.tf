output "for_application" {
  description = "Values for the audit variable of the application configuration."
  value = {
    account_id           = var.account_id
    audit_bucket         = module.audit_worm.name
    audit_retention_days = var.audit_retention_days
    control_bucket       = module.restore_controls.name
    signing_key_arn      = aws_kms_key.audit_signing.arn
    audit_key_arn        = aws_kms_key.storage["audit-batches"].arn
    control_key_arn      = aws_kms_key.storage["restore-controls"].arn
    vault_arn            = aws_backup_vault.database.arn
  }
}

locals {
  name             = "benems-${var.environment}"
  application_root = "arn:aws:iam::${var.application_account_id}:root"

  # Roles that the application configuration creates. The policies here name them in a condition instead of
  # as principals, so this account can be set up before they exist.
  role_prefix     = "arn:aws:iam::${var.application_account_id}:role/${local.name}"
  audit_writers   = ["${local.role_prefix}-operations"]
  control_writers = [for role in ["operations", "web", "release"] : "${local.role_prefix}-${role}"]
  control_readers = concat(local.control_writers, ["${local.role_prefix}-drill"])
  # The documentation names both: the role of the backup plan, and the service's own role in the same account.
  backup_writers = [
    "${local.role_prefix}-backup",
    "arn:aws:iam::${var.application_account_id}:role/aws-service-role/backup.amazonaws.com/AWSServiceRoleForBackup",
  ]
  audit_bucket     = "${local.name}-audit-worm-${var.account_id}"
  control_bucket   = "${local.name}-restore-controls-${var.account_id}"
  access_logs_name = "${local.name}-audit-access-logs-${var.account_id}"

  account_administration = {
    Sid       = "AccountAdministration"
    Effect    = "Allow"
    Principal = { AWS = "arn:aws:iam::${var.account_id}:root" }
    Action    = "kms:*"
    Resource  = "*"
  }
}

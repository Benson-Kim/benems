locals {
  name = "benems-${var.environment}"

  # The load balancer is the only proxy in front of the application and appends the caller's address to
  # X-Forwarded-For. Putting a content delivery network in front would make this 2.
  trusted_proxy_count = 1
  web_port            = 8000

  account_root = "arn:aws:iam::${var.account_id}:root"
  role_arn     = { for role in local.task_roles : role => "arn:aws:iam::${var.account_id}:role/${local.name}-${role}" }
  task_roles   = concat(["web", "documents", "operations", "migrator", "drill"], local.release_role, local.socket_role)
  release_role = var.account_release_task ? ["release"] : []
  socket_role  = var.live_signals == null ? [] : ["socket"]

  bucket_names = {
    quarantine            = "${local.name}-quarantine-${var.account_id}"
    clean                 = "${local.name}-clean-${var.account_id}"
    exports               = "${local.name}-exports-${var.account_id}"
    e2ee                  = "${local.name}-e2ee-${var.account_id}"
    safeguarding_evidence = "${local.name}-evidence-${var.account_id}"
    logs                  = "${local.name}-logs-${var.account_id}"
  }
  audit_bucket_arn   = "arn:aws:s3:::${var.audit.audit_bucket}"
  control_bucket_arn = "arn:aws:s3:::${var.audit.control_bucket}"
}

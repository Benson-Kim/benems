output "load_balancer" {
  description = "Point each host name at this name."
  value       = aws_lb.this.dns_name
}

output "mail_dns_tokens" {
  description = "Publish each as <token>._domainkey.<mail domain>, a CNAME for <token>.dkim.amazonses.com or the region's own name for it."
  value       = flatten(aws_sesv2_email_identity.this.dkim_signing_attributes[*].tokens)
}

output "deployment" {
  description = "Values the deployment workflow needs. None is secret."
  value = {
    services_role_arn   = aws_iam_role.deploy["services"].arn
    privileged_role_arn = aws_iam_role.deploy["privileged"].arn
    repository_url      = aws_ecr_repository.api.repository_url
    cluster             = aws_ecs_cluster.this.name
    subnets             = local.subnet_ids.tasks
    security_groups     = [aws_security_group.tasks.id]
  }
}

output "database" {
  description = "Where to run infra/database/roles.sql, and the secret holding the administrator's password."
  value = {
    address              = aws_db_instance.this.address
    administrator_secret = one(aws_db_instance.this.master_user_secret[*].secret_arn)
  }
}

output "account_release_task" {
  description = "Task definition for releasing accounts by hand, or null while account_release_task is false."
  value       = var.account_release_task ? local.task_family_arns.release : null
}

output "secrets_to_fill" {
  description = "Secrets an operator must give a value before the first deployment."
  value       = { for name, secret in aws_secretsmanager_secret.this : name => secret.arn }
}

output "calls" {
  description = "Host names to publish for calls and what each points at, or null while media is null."
  value = var.media == null ? null : {
    (local.rtc_host)   = aws_lb.this.dns_name
    (local.relay_host) = one(aws_lb.relay[*].dns_name)
  }
}

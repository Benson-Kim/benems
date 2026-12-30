# Checks the rules that must never be lost, with a stand-in for the cloud provider: no account is contacted.
mock_provider "aws" {
  override_during = plan

  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:af-south-1:111111111111:key/00000000-0000-0000-0000-000000000000" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::111111111111:role/example" }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com" }
  }
  mock_resource "aws_lb" {
    defaults = {
      arn        = "arn:aws:elasticloadbalancing:af-south-1:111111111111:loadbalancer/app/example/0000000000000000"
      arn_suffix = "app/example/0000000000000000"
    }
  }
  mock_resource "aws_lb_target_group" {
    defaults = {
      arn        = "arn:aws:elasticloadbalancing:af-south-1:111111111111:targetgroup/example/0000000000000000"
      arn_suffix = "targetgroup/example/0000000000000000"
    }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:af-south-1:111111111111:listener/app/example/0000000000000000/0000000000000000" }
  }
  mock_resource "aws_wafv2_web_acl" {
    defaults = { arn = "arn:aws:wafv2:af-south-1:111111111111:regional/webacl/example/00000000-0000-0000-0000-000000000000" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:af-south-1:111111111111:log-group:example" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:af-south-1:111111111111:example" }
  }
  mock_resource "aws_ecs_cluster" {
    defaults = { arn = "arn:aws:ecs:af-south-1:111111111111:cluster/example" }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = { arn = "arn:aws:ecs:af-south-1:111111111111:task-definition/example:1" }
  }
  mock_resource "aws_ecr_repository" {
    defaults = { arn = "arn:aws:ecr:af-south-1:111111111111:repository/example" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:af-south-1:111111111111:secret:example" }
  }
  mock_resource "aws_sesv2_email_identity" {
    defaults = { arn = "arn:aws:ses:af-south-1:111111111111:identity/example.org" }
  }
  mock_resource "aws_sesv2_configuration_set" {
    defaults = { arn = "arn:aws:ses:af-south-1:111111111111:configuration-set/example" }
  }
  mock_resource "aws_db_instance" {
    defaults = {
      arn                = "arn:aws:rds:af-south-1:111111111111:db:example"
      master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:af-south-1:111111111111:secret:example" }]
    }
  }
}

variables {
  account_id        = "111111111111"
  host_names        = ["app.example.org"]
  certificate_arn   = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000000"
  mail_from         = "noreply@example.org"
  mail_domain       = "example.org"
  image_tag         = "test"
  github_repository = "example@1/example@2"
  alert_emails      = ["operations@example.org"]
  audit = {
    account_id           = "222222222222"
    audit_bucket         = "example-audit"
    audit_retention_days = 3650
    control_bucket       = "example-controls"
    signing_key_arn      = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000001"
    audit_key_arn        = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000002"
    control_key_arn      = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000003"
    vault_arn            = "arn:aws:backup:af-south-1:222222222222:backup-vault:example"
  }
}

run "safety_rules" {
  command = plan

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.task["web"].policy).Statement :
      s.Effect == "Deny" && s.Action == "s3:PutObject" && s.Resource == [
        "arn:aws:s3:::benems-production-clean-111111111111/*", "arn:aws:s3:::benems-production-evidence-111111111111/*",
      ]
    ])
    error_message = "The web task must be refused writing checked files and evidence."
  }

  assert {
    condition = alltrue([
      for role in ["web", "documents", "operations", "drill"] : alltrue([
        for s in jsondecode(aws_iam_role_policy.task[role].policy).Statement :
        s.Effect == "Deny" || (s.Resource != "*" && !anytrue([for action in flatten([s.Action]) : strcontains(action, "*")]))
      ])
    ])
    error_message = "No task may be given a wildcard action or every resource."
  }

  assert {
    condition = alltrue([
      for role in ["web", "documents", "drill"] :
      !strcontains(aws_iam_role_policy.task[role].policy, var.audit.signing_key_arn) && !strcontains(aws_iam_role_policy.task[role].policy, "example-audit/")
    ])
    error_message = "Only the operations task may sign or store audit batches."
  }

  assert {
    condition = alltrue([
      for role in ["web", "drill"] : !strcontains(aws_iam_role_policy.task[role].policy, "kms:Sign")
    ])
    error_message = "Neither the web task nor the drill may sign anything."
  }

  assert {
    condition = (
      local.file_buckets.safeguarding_evidence.kms_key == "safeguarding" && local.file_buckets.e2ee.kms_key == "files" &&
      alltrue([
        for name in ["e2ee", "safeguarding_evidence"] :
        local.file_buckets[name].expire_after_days == null && local.file_buckets[name].previous_versions_days == 7
      ])
    )
    error_message = "Evidence has a key of its own, and neither bucket may drop a file by its age."
  }

  assert {
    condition     = !aws_db_instance.this.publicly_accessible && aws_db_instance.this.storage_encrypted && aws_db_instance.this.deletion_protection
    error_message = "The database must be private, encrypted and protected from deletion."
  }

  assert {
    condition     = one([for p in aws_db_parameter_group.this.parameter : p.value if p.name == "rds.force_ssl"]) == "1"
    error_message = "The database must refuse unencrypted connections."
  }

  assert {
    condition = anytrue([
      for v in jsondecode(aws_ecs_task_definition.this["web"].container_definitions)[0].environment :
      v.name == "TRUSTED_PROXY_COUNT" && v.value == "1"
    ]) && aws_lb.this.xff_header_processing_mode == "append"
    error_message = "One trusted proxy matches a load balancer that appends the caller's address."
  }
}

run "deployment_roles" {
  command = plan

  assert {
    condition = alltrue([
      for kind, environment in { services = "production", privileged = "production-privileged" } :
      jsondecode(aws_iam_role.deploy[kind].assume_role_policy).Statement[0].Condition.StringEquals == {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = "repo:example@1/example@2:ref:refs/heads/main:environment:${environment}"
      }
    ])
    error_message = "Only a job of the main branch in the role's own protected environment may sign in."
  }

  assert {
    condition = alltrue([
      for role in aws_iam_role.deploy : !strcontains(role.assume_role_policy, "token.actions.githubusercontent.com:ref")
    ])
    error_message = "The branch is pinned in the subject, not in a condition of its own."
  }

  assert {
    condition = one([
      for s in jsondecode(aws_iam_role_policy.deploy["services"].policy).Statement : sort(s.Resource) if s.Action == "iam:PassRole"
      ]) == sort([
      "arn:aws:iam::111111111111:role/benems-production-web",
      "arn:aws:iam::111111111111:role/benems-production-documents",
      "arn:aws:iam::111111111111:role/benems-production-execution",
    ])
    error_message = "Updating the services must not reach the signing key or the table owner's connection."
  }

  assert {
    condition     = !strcontains(aws_iam_role_policy.deploy["services"].policy, "ecs:RunTask")
    error_message = "Updating the services must not start a migration, whose command can be replaced."
  }

  assert {
    condition = alltrue([
      for policy in aws_iam_role_policy.deploy : alltrue([
        for s in jsondecode(policy.policy).Statement : !strcontains(jsonencode(s.Resource), "*") if s.Action == "iam:PassRole"
      ])
    ])
    error_message = "Each role that may be handed over must be named."
  }
}

run "services_act_for_this_account_only" {
  command = plan

  assert {
    condition = alltrue([
      for role in aws_iam_role.service :
      jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["aws:SourceAccount"] == "111111111111"
    ])
    error_message = "A cloud service may take on a role here only on behalf of this account."
  }

  assert {
    condition = alltrue([
      for s in concat(
        jsondecode(aws_sns_topic_policy.alerts.policy).Statement,
        jsondecode(aws_kms_key.this["operations"].policy).Statement,
      ) : contains(s.Principal.Service, "backup.amazonaws.com") && s.Condition.StringEquals["aws:SourceAccount"] == "111111111111"
      if s.Sid == "ServicesPublishAlerts"
    ])
    error_message = "Alerts, those about backups included, may come only from this account."
  }

  assert {
    condition = [
      for s in concat(
        jsondecode(aws_sns_topic_policy.alerts.policy).Statement,
        jsondecode(aws_kms_key.this["operations"].policy).Statement,
      ) : can(s.Condition) if s.Sid == "EventRulesPublishAlerts"
    ] == [false, false]
    error_message = "Event rules need both the topic and its key, without a condition they cannot meet."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(module.logs.policy).Statement :
      strcontains(jsonencode(s.Condition), ":111111111111:") || strcontains(jsonencode(s.Condition), "aws:SourceAccount") if s.Effect == "Allow"
    ])
    error_message = "Only services acting for this account may write access logs."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_kms_key.this["database"].policy).Statement :
      try(length(s.Condition.StringEquals["kms:ViaService"]), 0) == 2 && !contains(flatten([s.Action]), "kms:Encrypt")
      if s.Principal.AWS == "arn:aws:iam::222222222222:root"
    ])
    error_message = "The audit account may use the database key only through the backup and database services."
  }
}

run "audit_batches" {
  command = plan

  assert {
    condition     = local.tasks.operations.environment.AUDIT_RETENTION_DAYS == "3650"
    error_message = "The task that ships audit batches must lock them for as long as the audit bucket demands."
  }
}

run "request_filter" {
  command = plan

  assert {
    condition = alltrue([
      for name in [
        "AWSManagedRulesCommonRuleSet", "AWSManagedRulesKnownBadInputsRuleSet", "AWSManagedRulesSQLiRuleSet",
        "AWSManagedRulesAmazonIpReputationList", "AWSManagedRulesAnonymousIpList", "refuse-attack-bodies",
      ] : contains([for rule in aws_wafv2_web_acl.this.rule : rule.name], name)
    ])
    error_message = "A rule of the request filter is missing."
  }

  assert {
    condition = max([
      for rule in aws_wafv2_web_acl.this.rule : rule.priority if startswith(rule.name, "AWSManaged")
    ]...) < one([for rule in aws_wafv2_web_acl.this.rule : rule.priority if rule.name == "refuse-attack-bodies"])
    error_message = "The rule that reads labels must come after the rules that leave them."
  }

  assert {
    condition = alltrue([
      for path in [
        "/api/v1/auth/login", "/api/v1/invitations/accept", "/api/v1/account/password/change",
        "/api/v1/account/authenticators/totp", "/api/v1/mfa-recovery", "/api/v1/mfa-recovery/1/approve",
        "/api/v1/account-releases", "/api/v1/account-releases/1/approve",
      ] : can(regex(local.sign_in_paths, path))
    ]) && !can(regex(local.sign_in_paths, "/api/v1/imports"))
    error_message = "Every path that proves or changes who someone is must share the stricter limit."
  }

  assert {
    condition = alltrue([
      for path in [
        "/api/v1/imports/00000000-0000-0000-0000-000000000000/rows",
        "/api/v1/documents/00000000-0000-0000-0000-000000000000/content",
        "/api/v1/chat/attachments/00000000-0000-0000-0000-000000000000/bytes", "/api/v1/chat/reports",
      ] : can(regex(local.upload_paths, path))
      ]) && !anytrue([
      for path in [
        "/api/v1/imports", "/api/v1/erasures", "/api/v1/imports/00000000-0000-0000-0000-000000000000/commit",
        "/api/v1/erasures/api/v1/imports/00000000-0000-0000-0000-000000000000/rows", "/api/v1/chat/rooms",
      ] : can(regex(local.upload_paths, path))
    ])
    error_message = "Only uploads and imported rows may carry a body that looks like an attack."
  }

  assert {
    condition = alltrue([
      for name in ["authorization", "cookie", "x-csrftoken", "x-password-reset-key"] :
      contains(flatten(aws_wafv2_web_acl_logging_configuration.this.redacted_fields[*].single_header[*].name), name)
    ])
    error_message = "What signs someone in must never reach the logs."
  }
}

run "watches_connections_and_tasks" {
  command = plan

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.this["database-connections"].threshold < aws_cloudwatch_metric_alarm.this["database-connections-critical"].threshold &&
      aws_cloudwatch_metric_alarm.this["database-connections-critical"].threshold < tonumber(regex("benems_runtime LOGIN [A-Z ]*CONNECTION LIMIT ([0-9]+)", file("../../database/roles.sql"))[0])
    )
    error_message = "Both alarms must sound before the runtime role runs out of connections."
  }

  assert {
    condition = toset(flatten([
      for rule in aws_cloudwatch_event_rule.failed_task : jsondecode(rule.event_pattern).detail.taskDefinitionArn[*].prefix
      ])) == toset([
      for task in ["operations", "migrator", "drill", "documents", "release"] :
      "arn:aws:ecs:af-south-1:111111111111:task-definition/benems-production-${task}:"
    ])
    error_message = "Every task that is not a web server must raise an alarm when it fails."
  }
}

run "keeps_the_terminal_off" {
  command = plan

  assert {
    condition = (
      !contains(keys(aws_ecs_task_definition.this), "release") &&
      !contains(keys(aws_vpc_endpoint.service), "ssmmessages") &&
      alltrue([for service in aws_ecs_service.this : !service.enable_execute_command])
    )
    error_message = "Nobody may type into a task unless it is switched on for a restore."
  }
}

run "opens_no_sockets_without_a_broker" {
  command = plan

  assert {
    condition = (
      !contains(keys(aws_ecs_service.this), "socket") && length(aws_lb_listener_rule.socket) == 0 &&
      !contains(keys(local.task_secrets.web), "LIVE_SIGNALS_URL")
    )
    error_message = "Without a broker nothing would close a socket of someone whose access ended."
  }
}

run "keeps_sockets_open_with_a_broker" {
  command = plan

  variables {
    live_signals = { security_group_id = "sg-00000000000000000" }
  }

  assert {
    condition = (
      aws_ecs_service.this["socket"].desired_count == 1 &&
      aws_ecs_service.this["socket"].deployment_maximum_percent == 100
    )
    error_message = "Two socket tasks would open more database connections than are set aside for them."
  }

  assert {
    condition     = aws_lb_listener_rule.socket[0].priority < aws_lb_listener_rule.web.priority && aws_lb.this.idle_timeout > 25
    error_message = "Sockets need their own rule before the general one, and a heartbeat more often than the idle limit."
  }

  assert {
    condition     = !contains(keys(aws_iam_role_policy.task), "socket")
    error_message = "The task that keeps sockets open needs no rights in the cloud account."
  }

  assert {
    condition = alltrue([
      for role in ["web", "operations", "documents", "socket"] : local.task_secrets[role].LIVE_SIGNALS_URL == "live-signals-url"
    ]) && !contains(keys(local.task_secrets.migrator), "LIVE_SIGNALS_URL")
    error_message = "Every task that can end someone's access must be able to say so."
  }
}

run "every_task_can_start" {
  command = plan

  variables {
    live_signals         = { security_group_id = "sg-00000000000000000" }
    account_release_task = true
  }

  assert {
    condition = alltrue([
      for task in aws_ecs_task_definition.this : length(setsubtract([
        "QUARANTINE_BUCKET", "CLEAN_BUCKET", "EXPORTS_BUCKET", "E2EE_BUCKET", "SAFEGUARDING_EVIDENCE_BUCKET",
        "DOCUMENTS_KMS_KEY_ID", "SAFEGUARDING_KMS_KEY_ID", "RESTORE_CONTROL_BUCKET",
      ], jsondecode(task.container_definitions)[0].environment[*].name)) == 0
    ])
    error_message = "The server refuses to start without these, also in a task that never touches a file."
  }
}

run "every_file_can_be_reached" {
  command = plan

  assert {
    condition = alltrue([
      for name in keys(local.file_buckets) : anytrue([
        for s in jsondecode(aws_vpc_endpoint.storage.policy).Statement :
        s.Sid == "OwnBuckets" && contains(s.Resource, "arn:aws:s3:::${local.bucket_names[name]}/*")
      ])
    ])
    error_message = "Tasks reach files only through this route, so it must let through every bucket of files."
  }
}

run "keeps_chat_going_without_a_documents_worker" {
  command = plan

  assert {
    condition     = var.documents_worker.count == 0 && contains(keys(aws_scheduler_schedule.operations), "kh_tend_chat")
    error_message = "Without this command messages stop being accepted after a few months."
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.chat_months_ahead.threshold == 2 &&
      aws_cloudwatch_metric_alarm.chat_months_ahead.treat_missing_data == "breaching"
    )
    error_message = "Too few months ahead, and a command that no longer reports, must both raise the alarm."
  }
}

run "watches_failed_safeguarding_work" {
  command = plan

  assert {
    condition = length(setsubtract([
      "file_chore_failed", "chat_evidence_failed", "chat_referral_failed", "chat_report_without_reader",
    ], values(local.message_alarms)[*].text)) == 0
    error_message = "Work on a case that stops must reach a person."
  }

  assert {
    condition = toset([
      for alarm in values(local.message_alarms) : alarm.role if alarm.text == "chat_report_without_reader"
    ]) == toset(["web", "operations"])
    error_message = "A report nobody can handle must reach a person, whether it is new or lost its last custodian."
  }
}

run "watches_a_running_documents_worker" {
  command = plan

  variables {
    documents_worker = { count = 1 }
  }

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.file_queue_age) == 1 && aws_cloudwatch_metric_alarm.file_queue_age[0].treat_missing_data == "breaching"
    error_message = "A worker that stops reporting must raise the alarm."
  }
}

run "account_release_task" {
  command = plan

  variables {
    account_release_task = true
  }

  assert {
    condition     = contains(keys(aws_vpc_endpoint.service), "ssmmessages") && !strcontains(aws_iam_role_policy.task["release"].policy, "example-audit/")
    error_message = "The task needs its own way in, and no access to the audit trail."
  }

  assert {
    condition = alltrue([
      for name, task in aws_ecs_task_definition.this : (
        jsondecode(task.container_definitions)[0].linuxParameters.capabilities.drop == ["ALL"] &&
        jsondecode(task.container_definitions)[0].user == "10001:10001" &&
        jsondecode(task.container_definitions)[0].readonlyRootFilesystem == (name != "release")
      )
    ])
    error_message = "Every container gives up all capabilities, and only the terminal's may write to its own files."
  }
}

run "refuses_one_account_for_both" {
  command = plan

  variables {
    account_id = "222222222222"
  }

  expect_failures = [var.audit]
}

run "refuses_a_moving_image_tag" {
  command = plan

  variables {
    image_tag = "latest"
  }

  expect_failures = [var.image_tag]
}

run "refuses_no_image_tag" {
  command = plan

  variables {
    image_tag = ""
  }

  expect_failures = [var.image_tag]
}

run "refuses_one_environment_for_both_deployments" {
  command = plan

  variables {
    github_privileged_environment = "production"
  }

  expect_failures = [var.github_privileged_environment]
}

run "refuses_a_key_of_another_account" {
  command = plan

  variables {
    audit = {
      account_id           = "222222222222"
      audit_bucket         = "example-audit"
      audit_retention_days = 2562
      control_bucket       = "example-controls"
      signing_key_arn      = "arn:aws:kms:af-south-1:333333333333:key/00000000-0000-0000-0000-000000000001"
      audit_key_arn        = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000002"
      control_key_arn      = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000003"
      vault_arn            = "arn:aws:backup:af-south-1:222222222222:backup-vault:example"
    }
  }

  expect_failures = [var.audit]
}

run "refuses_a_shorter_audit_lock" {
  command = plan

  variables {
    audit = {
      account_id           = "222222222222"
      audit_bucket         = "example-audit"
      audit_retention_days = 2561
      control_bucket       = "example-controls"
      signing_key_arn      = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000001"
      audit_key_arn        = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000002"
      control_key_arn      = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000003"
      vault_arn            = "arn:aws:backup:af-south-1:222222222222:backup-vault:example"
    }
  }

  expect_failures = [var.audit]
}

run "sends_queued_email" {
  command = plan

  assert {
    condition = toset([
      for role, statements in local.task_statements : role if contains(statements[*].Sid, "SendEmail")
    ]) == toset(["web", "operations"])
    error_message = "Only the web server and the scheduled commands may send email."
  }

  assert {
    condition     = contains(keys(aws_scheduler_schedule.operations), "kh_send_notices")
    error_message = "Queued notices must be sent on a schedule."
  }

  assert {
    condition     = length([for alarm in values(local.message_alarms) : alarm if alarm.text == "notice_not_delivered" && alarm.role == "operations"]) == 1
    error_message = "A notice that was not delivered must reach a person."
  }
}

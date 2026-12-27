locals {
  log_groups = merge(
    { for role in local.task_roles : role => "/${local.name}/${role}" },
    {
      network          = "/${local.name}/network"
      firewall         = "aws-waf-logs-${local.name}"
      database-log     = "/aws/rds/instance/${local.name}/postgresql"
      database-upgrade = "/aws/rds/instance/${local.name}/upgrade"
    },
  )

  # Services that send to the alert topic and say which account they act for.
  alert_publishers = ["cloudwatch.amazonaws.com", "backup.amazonaws.com"]

  # Log entries that must reach a person. Each text is a constant in the server.
  message_alarms = {
    trap-read           = { role = "web", field = "message", text = "Trap record read" }
    trap-read-late      = { role = "operations", field = "message", text = "Trap record read" }
    trap-unhandled      = { role = "web", field = "message", text = "Trap hit could not be handled yet" }
    file-job-failed     = { role = "documents", field = "event", text = "file_job_failed" }
    file-chore-failed   = { role = "documents", field = "event", text = "file_chore_failed" }
    scanner-unavailable = { role = "documents", field = "event", text = "scanner_unavailable" }
    chat-file-failed    = { role = "documents", field = "event", text = "chat_evidence_failed" }
    chat-case-failed    = { role = "documents", field = "event", text = "chat_referral_failed" }
    chat-report-unread  = { role = "web", field = "event", text = "chat_report_without_reader" }
    # Custodians come and go, so the regular task looks at open reports again.
    chat-report-unread-later = { role = "operations", field = "event", text = "chat_report_without_reader" }
  }

  metric_alarms = {
    server-errors = {
      namespace  = "AWS/ApplicationELB", metric = "HTTPCode_Target_5XX_Count", statistic = "Sum", threshold = 10
      dimensions = { LoadBalancer = aws_lb.this.arn_suffix }
    }
    unhealthy-web = {
      namespace  = "AWS/ApplicationELB", metric = "UnHealthyHostCount", statistic = "Maximum", threshold = 1
      dimensions = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.web.arn_suffix }
    }
    database-cpu = {
      namespace  = "AWS/RDS", metric = "CPUUtilization", statistic = "Average", threshold = 85
      dimensions = { DBInstanceIdentifier = local.name }
    }
    # The runtime role may hold 60 connections (infra/database/roles.sql); after that, requests fail.
    database-connections = {
      namespace  = "AWS/RDS", metric = "DatabaseConnections", statistic = "Maximum", threshold = 45
      dimensions = { DBInstanceIdentifier = local.name }
    }
    database-connections-critical = {
      namespace  = "AWS/RDS", metric = "DatabaseConnections", statistic = "Maximum", threshold = 52
      dimensions = { DBInstanceIdentifier = local.name }
    }
    schedule-not-started = {
      namespace  = "AWS/Scheduler", metric = "TargetErrorCount", statistic = "Sum", threshold = 1
      dimensions = { ScheduleGroup = local.name }
    }
  }
}

resource "aws_cloudwatch_log_group" "this" {
  for_each = local.log_groups

  name              = each.value
  retention_in_days = 400
  kms_key_id        = aws_kms_key.this["operations"].arn
}

resource "aws_sns_topic" "alerts" {
  name              = "${local.name}-alerts"
  kms_master_key_id = aws_kms_key.this["operations"].arn
}

resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "ServicesPublishAlerts"
        Effect    = "Allow"
        Principal = { Service = local.alert_publishers }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alerts.arn
        Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
      },
      {
        # A condition here would silence every failed task: event rules cannot meet one on an encrypted topic.
        Sid       = "EventRulesPublishAlerts"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alerts.arn
      },
    ]
  })
}

resource "aws_sns_topic_subscription" "alerts" {
  for_each = toset(var.alert_emails)

  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.key
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each = local.metric_alarms

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = "See the runbook in infra/README.md"
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  statistic           = each.value.statistic
  dimensions          = each.value.dimensions
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value.threshold
  period              = 300
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "database_storage" {
  alarm_name          = "${local.name}-database-storage"
  alarm_description   = "Less than 3 GB of database storage is free"
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  statistic           = "Minimum"
  dimensions          = { DBInstanceIdentifier = local.name }
  comparison_operator = "LessThanThreshold"
  threshold           = 3 * 1024 * 1024 * 1024
  period              = 300
  evaluation_periods  = 1
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

# Schedules switched off for a restore and forgotten produce no error, so silence itself is the signal.
resource "aws_cloudwatch_metric_alarm" "schedules_silent" {
  alarm_name          = "${local.name}-schedules-silent"
  alarm_description   = "No maintenance command was started for an hour"
  namespace           = "AWS/Scheduler"
  metric_name         = "InvocationAttemptCount"
  statistic           = "Sum"
  dimensions          = { ScheduleGroup = local.name }
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  period              = 3600
  evaluation_periods  = 1
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_log_metric_filter" "message" {
  for_each = local.message_alarms

  name           = "${local.name}-${each.key}"
  log_group_name = aws_cloudwatch_log_group.this[each.value.role].name
  pattern        = "{ $.${each.value.field} = \"${each.value.text}\" }"

  metric_transformation {
    namespace = local.name
    name      = each.key
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "message" {
  for_each = local.message_alarms

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = "The ${each.value.role} task logged: ${each.value.text}. See infra/README.md"
  namespace           = local.name
  metric_name         = each.key
  statistic           = "Sum"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_log_metric_filter" "file_queue_age" {
  name           = "${local.name}-file-queue-age"
  log_group_name = aws_cloudwatch_log_group.this["documents"].name
  pattern        = "{ $.event = \"file_queue_age_seconds\" }"

  metric_transformation {
    namespace = local.name
    name      = "file-queue-age"
    value     = "$.seconds"
    unit      = "Seconds"
  }
}

# Each worker reports every minute, so silence means that none is running.
resource "aws_cloudwatch_metric_alarm" "file_queue_age" {
  count = var.documents_worker.count > 0 ? 1 : 0

  alarm_name          = "${local.name}-file-queue-age"
  alarm_description   = "Files have waited over ten minutes, or no documents worker is running. See infra/README.md"
  namespace           = local.name
  metric_name         = "file-queue-age"
  statistic           = "Maximum"
  comparison_operator = "GreaterThanThreshold"
  threshold           = 600
  period              = 300
  evaluation_periods  = 3
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_log_metric_filter" "chat_months_ahead" {
  name           = "${local.name}-chat-months-ahead"
  log_group_name = aws_cloudwatch_log_group.this["operations"].name
  pattern        = "{ $.event = \"chat_months_ahead\" }"

  metric_transformation {
    namespace = local.name
    name      = "chat-months-ahead"
    value     = "$.months"
  }
}

# Messages are stored by month, and one that has no month to go to is refused for everyone. Silence means that the
# command that prepares them no longer runs.
resource "aws_cloudwatch_metric_alarm" "chat_months_ahead" {
  alarm_name          = "${local.name}-chat-months-ahead"
  alarm_description   = "Fewer than two months are prepared for messages, or kh_tend_chat no longer runs. See infra/README.md"
  namespace           = local.name
  metric_name         = "chat-months-ahead"
  statistic           = "Minimum"
  comparison_operator = "LessThanThreshold"
  threshold           = 2
  period              = 3600
  evaluation_periods  = 2
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

# A command that ends with an error, such as an audit batch that could not be stored. The worker and the release
# task run until they are told to stop, and 143 is how a process reports that.
locals {
  watched_tasks = {
    command = { families = ["operations", "migrator", "drill"], expected_exits = [0] }
    waiting = { families = ["documents", "release"], expected_exits = [0, 143] }
  }
}

resource "aws_cloudwatch_event_rule" "failed_task" {
  for_each = local.watched_tasks

  name        = "${local.name}-failed-${each.key}"
  description = "One of these tasks failed: ${join(", ", each.value.families)}"

  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn = [aws_ecs_cluster.this.arn]
      # Not the task's group, which names the service instead of the family once a service starts the task.
      taskDefinitionArn = [
        for name in each.value.families :
        { prefix = "arn:aws:ecs:${var.region}:${var.account_id}:task-definition/${local.name}-${name}:" }
      ]
      lastStatus = ["STOPPED"]
      "$or" = [
        { containers = { exitCode = [{ anything-but = each.value.expected_exits }] } },
        { stopCode = ["TaskFailedToStart"] },
      ]
    }
  })
}

resource "aws_cloudwatch_event_target" "failed_task" {
  for_each = local.watched_tasks

  rule      = aws_cloudwatch_event_rule.failed_task[each.key].name
  target_id = "alerts"
  arn       = aws_sns_topic.alerts.arn
}

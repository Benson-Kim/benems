resource "aws_ecs_cluster" "this" {
  name = local.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

locals {
  environment_values = {
    ENVIRONMENT_NAME       = var.environment
    DJANGO_SETTINGS_MODULE = "config.settings.production"
    ALLOWED_HOSTS          = join(",", var.host_names)
    CSRF_TRUSTED_ORIGINS   = join(",", [for host in var.host_names : "https://${host}"])
    AWS_REGION             = var.region
    RESTORE_CONTROL_BUCKET = var.audit.control_bucket
    SES_FROM_ADDRESS       = var.mail_from
    DATABASE_CA_BUNDLE     = "/etc/ssl/certs/database-ca.pem"
    TRUSTED_PROXY_COUNT    = tostring(local.trusted_proxy_count)
  }

  file_values = {
    QUARANTINE_BUCKET    = local.bucket_names.quarantine
    CLEAN_BUCKET         = local.bucket_names.clean
    EXPORTS_BUCKET       = local.bucket_names.exports
    DOCUMENTS_KMS_KEY_ID = aws_kms_key.this["files"].arn
  }

  # Without a scanner the worker refuses every upload.
  scanner_values = var.malware_scanner == null ? {} : {
    MALWARE_SCANNER_HOST = var.malware_scanner.host
    MALWARE_SCANNER_PORT = tostring(var.malware_scanner.port)
  }

  tasks = merge(
    {
      web = {
        cpu    = var.web.cpu
        memory = var.web.memory
        command = [
          "gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:${local.web_port}", "--workers", "2",
          "--threads", "4", "--timeout", "30", "--worker-tmp-dir", "/dev/shm",
        ]
        # Health checks name the task by its address, which the server must then accept as its own.
        environment = merge(local.file_values, { ALLOW_OWN_ADDRESS = "true" })
      }
      operations = {
        cpu     = 256
        memory  = 512
        command = ["python", "manage.py", "check", "--deploy"]
        environment = {
          AUDIT_WORM_BUCKET    = var.audit.audit_bucket
          AUDIT_SIGNING_KEY_ID = var.audit.signing_key_arn
          AUDIT_RETENTION_DAYS = tostring(var.audit.audit_retention_days)
        }
      }
      drill = {
        cpu         = 256
        memory      = 512
        command     = ["python", "manage.py", "check", "--deploy"]
        environment = {}
      }
      migrator = {
        cpu         = 256
        memory      = 512
        command     = ["python", "manage.py", "migrate", "--noinput"]
        environment = {}
      }
    },
    # Waits for the custodians, then ends by itself.
    { for name in local.release_role : name => {
      cpu         = 256
      memory      = 512
      command     = ["sleep", "3600"]
      environment = {}
    } },
    {
      documents = {
        cpu         = var.documents_worker.cpu
        memory      = var.documents_worker.memory
        command     = ["python", "manage.py", "process_files"]
        environment = merge(local.file_values, local.scanner_values)
      }
    },
  )

  task_family_arns = {
    for name in local.task_roles : name => "arn:aws:ecs:${var.region}:${var.account_id}:task-definition/${local.name}-${name}"
  }
}

resource "aws_ecs_task_definition" "this" {
  for_each = local.tasks

  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  task_role_arn            = aws_iam_role.task[each.key].arn
  execution_role_arn       = aws_iam_role.execution[local.execution_role[each.key]].arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  volume {
    name = "scratch"
  }

  # The cloud provider does not support a terminal in a container whose root file system is read-only, because its
  # agent writes there. That is the only restriction the release task goes without.
  container_definitions = jsonencode([{
    name                   = "app"
    image                  = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
    command                = each.value.command
    essential              = true
    user                   = "10001:10001"
    readonlyRootFilesystem = each.key != "release"
    linuxParameters        = { initProcessEnabled = true, capabilities = { drop = ["ALL"] } }
    mountPoints            = [{ sourceVolume = "scratch", containerPath = "/tmp", readOnly = false }]
    stopTimeout            = 60

    portMappings = each.key == "web" ? [{ containerPort = local.web_port, protocol = "tcp" }] : []

    environment = [
      for key, value in merge(local.environment_values, each.value.environment) : { name = key, value = value }
    ]
    secrets = [
      for key, secret in local.task_secrets[each.key] : { name = key, valueFrom = aws_secretsmanager_secret.this[secret].arn }
    ]

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this[each.key].name
        awslogs-region        = var.region
        awslogs-stream-prefix = each.key
      }
    }
  }])
}

locals {
  services = { web = var.web.count, documents = var.documents_worker.count }
}

resource "aws_ecs_service" "this" {
  for_each = local.services

  name            = each.key
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.this[each.key].arn
  desired_count   = var.maintenance ? 0 : each.value
  launch_type     = "FARGATE"

  platform_version                  = "LATEST"
  propagate_tags                    = "SERVICE"
  enable_execute_command            = false
  health_check_grace_period_seconds = each.key == "web" ? 60 : null

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = local.subnet_ids.tasks
    security_groups  = each.key == "web" ? [aws_security_group.tasks.id, aws_security_group.web.id] : [aws_security_group.tasks.id]
    assign_public_ip = false
  }

  dynamic "load_balancer" {
    for_each = each.key == "web" ? [1] : []

    content {
      target_group_arn = aws_lb_target_group.web.arn
      container_name   = "app"
      container_port   = local.web_port
    }
  }

  # Deployments register a new task definition and move the service to it.
  lifecycle {
    ignore_changes = [task_definition]
  }

  depends_on = [aws_lb_listener.https]
}

resource "aws_scheduler_schedule_group" "this" {
  name = local.name
}

resource "aws_scheduler_schedule" "operations" {
  for_each = var.schedules

  name                         = replace(each.key, "_", "-")
  group_name                   = aws_scheduler_schedule_group.this.name
  schedule_expression          = each.value
  state                        = var.maintenance ? "DISABLED" : "ENABLED"
  schedule_expression_timezone = "Etc/UTC"
  kms_key_arn                  = aws_kms_key.this["operations"].arn

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.this.arn
    role_arn = aws_iam_role.service["scheduler"].arn
    input    = jsonencode({ containerOverrides = [{ name = "app", command = ["python", "manage.py", each.key] }] })

    ecs_parameters {
      # Without a revision number each run uses the latest one, so a deployment reaches these tasks too.
      task_definition_arn = local.task_family_arns.operations
      launch_type         = "FARGATE"
      platform_version    = "LATEST"

      network_configuration {
        subnets          = local.subnet_ids.tasks
        security_groups  = [aws_security_group.tasks.id]
        assign_public_ip = false
      }
    }

    # Every command picks up what a missed run left, so an old run is not worth repeating.
    retry_policy {
      maximum_event_age_in_seconds = 300
      maximum_retry_attempts       = 2
    }
  }

  depends_on = [aws_ecs_task_definition.this]
}

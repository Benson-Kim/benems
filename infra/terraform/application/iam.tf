locals {
  bucket_arns = { for purpose, name in local.bucket_names : purpose => "arn:aws:s3:::${name}" }

  through_storage = { StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" } }

  use_files_key = {
    Sid       = "FilesKey"
    Effect    = "Allow"
    Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
    Resource  = aws_kms_key.this["files"].arn
    Condition = local.through_storage
  }

  use_safeguarding_key = {
    Sid       = "SafeguardingKey"
    Effect    = "Allow"
    Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
    Resource  = aws_kms_key.this["safeguarding"].arn
    Condition = local.through_storage
  }

  send_email = {
    Sid       = "SendEmail"
    Effect    = "Allow"
    Action    = ["ses:SendEmail", "ses:SendRawEmail"]
    Resource  = [aws_sesv2_email_identity.this.arn, aws_sesv2_configuration_set.this.arn]
    Condition = { StringEquals = { "ses:FromAddress" = var.mail_from } }
  }

  write_restore_controls = [
    {
      Sid      = "RestoreControls"
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:GetObject"]
      Resource = "${local.control_bucket_arn}/restore-controls/v1/*"
    },
    {
      Sid       = "ListRestoreControls"
      Effect    = "Allow"
      Action    = "s3:ListBucket"
      Resource  = local.control_bucket_arn
      Condition = { StringLike = { "s3:prefix" = "restore-controls/v1/*" } }
    },
    {
      Sid       = "RestoreControlKey"
      Effect    = "Allow"
      Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
      Resource  = var.audit.control_key_arn
      Condition = local.through_storage
    },
  ]

  task_statements = {
    web = concat(local.write_restore_controls, [
      local.use_files_key,
      {
        Sid       = "OpenEvidence"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = aws_kms_key.this["safeguarding"].arn
        Condition = local.through_storage
      },
      {
        Sid      = "StoreUploads"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = ["${local.bucket_arns.quarantine}/*", "${local.bucket_arns.e2ee}/*"]
      },
      {
        Sid    = "ServeFiles"
        Effect = "Allow"
        Action = "s3:GetObject"
        Resource = [
          "${local.bucket_arns.clean}/*", "${local.bucket_arns.exports}/*", "${local.bucket_arns.e2ee}/*",
          "${local.bucket_arns.safeguarding_evidence}/*",
        ]
      },
      {
        Sid      = "NeverPublishAFile"
        Effect   = "Deny"
        Action   = "s3:PutObject"
        Resource = ["${local.bucket_arns.clean}/*", "${local.bucket_arns.safeguarding_evidence}/*"]
      },
      local.send_email,
    ])

    documents = concat([
      local.use_files_key,
      local.use_safeguarding_key,
      {
        Sid      = "TakeUploads"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:DeleteObject"]
        Resource = ["${local.bucket_arns.quarantine}/*", "${local.bucket_arns.e2ee}/*"]
      },
      {
        Sid    = "PublishCheckedFilesAndExports"
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:AbortMultipartUpload", "s3:DeleteObject"]
        Resource = [
          "${local.bucket_arns.clean}/*", "${local.bucket_arns.exports}/*",
          "${local.bucket_arns.safeguarding_evidence}/*",
        ]
      },
      {
        Sid      = "PackEvidence"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${local.bucket_arns.safeguarding_evidence}/*"
      },
      {
        Sid      = "SignReferrals"
        Effect   = "Allow"
        Action   = ["kms:Sign", "kms:GetPublicKey"]
        Resource = aws_kms_key.referral_signing.arn
      },
      # A legal hold placed just after a file was removed brings it back, by deleting the marker over its versions.
      {
        Sid      = "RecoverRemovedFiles"
        Effect   = "Allow"
        Action   = "s3:DeleteObjectVersion"
        Resource = [for bucket in keys(local.file_buckets) : "${local.bucket_arns[bucket]}/*"]
      },
      {
        Sid      = "FindRemovedFiles"
        Effect   = "Allow"
        Action   = "s3:ListBucketVersions"
        Resource = [for bucket in keys(local.file_buckets) : local.bucket_arns[bucket]]
      },
      ], flatten([
        for purpose in local.recording_purposes : [
          {
            Sid      = "SealAndRemoveRecordings"
            Effect   = "Allow"
            Action   = ["s3:GetObject", "s3:DeleteObject"]
            Resource = "${local.bucket_arns[purpose]}/*"
          },
          {
            Sid       = "RecordingsKey"
            Effect    = "Allow"
            Action    = "kms:Decrypt"
            Resource  = aws_kms_key.this["recordings"].arn
            Condition = local.through_storage
          },
        ]
    ]))

    operations = concat(local.write_restore_controls, [
      local.send_email,
      {
        Sid      = "ShipAuditBatches"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:PutObjectRetention", "s3:GetObject"]
        Resource = "${local.audit_bucket_arn}/audit/v1/*"
      },
      {
        Sid       = "ListAuditBatches"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = local.audit_bucket_arn
        Condition = { StringLike = { "s3:prefix" = "audit/v1/*" } }
      },
      {
        Sid       = "AuditBatchKey"
        Effect    = "Allow"
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = var.audit.audit_key_arn
        Condition = local.through_storage
      },
      {
        Sid      = "SignAuditBatches"
        Effect   = "Allow"
        Action   = ["kms:Sign", "kms:GetPublicKey"]
        Resource = var.audit.signing_key_arn
      },
    ])

    # Rehearses on a restored copy: it reads the restore controls but can change nothing outside that copy.
    drill = [
      {
        Sid      = "ReadRestoreControls"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${local.control_bucket_arn}/restore-controls/v1/*"
      },
      {
        Sid       = "ListRestoreControls"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = local.control_bucket_arn
        Condition = { StringLike = { "s3:prefix" = "restore-controls/v1/*" } }
      },
      {
        Sid       = "RestoreControlKey"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = var.audit.control_key_arn
        Condition = local.through_storage
      },
    ]
  }

  release_statements = concat(local.write_restore_controls, [
    {
      Sid    = "Terminal"
      Effect = "Allow"
      Action = [
        "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel", "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel",
      ]
      Resource = "*"
    },
    {
      Sid      = "FindTerminalLog"
      Effect   = "Allow"
      Action   = "logs:DescribeLogGroups"
      Resource = "*"
    },
    {
      Sid      = "WriteTerminalLog"
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:DescribeLogStreams", "logs:PutLogEvents"]
      Resource = [for name, group in aws_cloudwatch_log_group.this : "${group.arn}:*" if name == "release"]
    },
  ])

  # Each connection has its own starting identity, so only the migration task can be given the owner's.
  execution_role = { for role in local.task_roles : role => contains(["migrator", "drill"], role) ? "execution-${role}" : "execution" }
  execution_secrets = {
    execution          = values(local.task_secrets.operations)
    execution-migrator = values(local.task_secrets.migrator)
    execution-drill    = values(local.task_secrets.drill)
  }

  service_roles = {
    flow-logs           = "vpc-flow-logs.amazonaws.com"
    database-monitoring = "monitoring.rds.amazonaws.com"
    backup              = "backup.amazonaws.com"
    scheduler           = "scheduler.amazonaws.com"
  }
}

resource "aws_iam_role" "task" {
  for_each = toset(local.task_roles)

  name = "${local.name}-${each.key}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${var.region}:${var.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "task" {
  for_each = {
    for role, statements in merge(local.task_statements, { release = local.release_statements }) :
    role => jsonencode({ Version = "2012-10-17", Statement = statements }) if contains(local.task_roles, role)
  }

  name = "access"
  role = aws_iam_role.task[each.key].id

  policy = each.value
}

resource "aws_iam_role" "execution" {
  for_each = local.execution_secrets

  name = "${local.name}-${each.key}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${var.region}:${var.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "execution" {
  for_each = local.execution_secrets

  name = "start-tasks"
  role = aws_iam_role.execution[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SignInToRegistry"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid      = "PullImage"
        Effect   = "Allow"
        Action   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = aws_ecr_repository.api.arn
      },
      {
        Sid      = "WriteLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [for role in local.task_roles : "${aws_cloudwatch_log_group.this[role].arn}:*"]
      },
      {
        Sid      = "ReadSecrets"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = [for name in each.value : aws_secretsmanager_secret.this[name].arn]
      },
      {
        Sid       = "DecryptSecrets"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = aws_kms_key.this["operations"].arn
        Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com" } }
      },
    ]
  })
}

resource "aws_iam_role" "service" {
  for_each = local.service_roles

  name = "${local.name}-${each.key}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = each.value }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "service" {
  for_each = {
    database-monitoring = "arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
    backup              = "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup"
  }

  role       = aws_iam_role.service[each.key].name
  policy_arn = each.value
}

resource "aws_iam_role_policy" "flow_logs" {
  name = "write-flow-logs"
  role = aws_iam_role.service["flow-logs"].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = "${aws_cloudwatch_log_group.this["network"].arn}:*"
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  name = "run-operations"
  role = aws_iam_role.service["scheduler"].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "RunOperationsTask"
        Effect    = "Allow"
        Action    = "ecs:RunTask"
        Resource  = [local.task_family_arns.operations, "${local.task_family_arns.operations}:*"]
        Condition = { ArnEquals = { "ecs:cluster" = aws_ecs_cluster.this.arn } }
      },
      {
        Sid      = "ReadSchedules"
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = aws_kms_key.this["operations"].arn
      },
      {
        Sid       = "HandOverItsRoles"
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = [aws_iam_role.task["operations"].arn, aws_iam_role.execution["execution"].arn]
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      },
    ]
  })
}

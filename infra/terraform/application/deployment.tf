# Lets the deployment workflow sign in with a short-lived identity token, so no cloud key is stored with
# the repository.
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# Passing a role to a task is the right to run any code with it, so the two kinds of deployment are kept apart.
# A job that only updates the services cannot reach the audit signing key or the table owner's connection.
locals {
  deploy_roles = {
    services = {
      name            = "${local.name}-deploy"
      environment     = var.github_environment
      tasks           = concat(["web", "documents"], local.socket_role, local.webhook_role, local.watcher_role)
      execution_roles = ["execution"]
    }
    privileged = {
      name            = "${local.name}-deploy-privileged"
      environment     = var.github_privileged_environment
      tasks           = ["operations", "migrator", "drill"]
      execution_roles = ["execution", "execution-migrator", "execution-drill"]
    }
  }

  deploy_statements = {
    services = [
      {
        Sid      = "SignInToRegistry"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "PushImage"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload", "ecr:DescribeImages",
          "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.api.arn
      },
      {
        Sid      = "UpdateServices"
        Effect   = "Allow"
        Action   = ["ecs:UpdateService", "ecs:DescribeServices"]
        Resource = "arn:aws:ecs:${var.region}:${var.account_id}:service/${local.name}/*"
      },
    ]
    privileged = [
      {
        Sid       = "RunMigrations"
        Effect    = "Allow"
        Action    = "ecs:RunTask"
        Resource  = [local.task_family_arns.migrator, "${local.task_family_arns.migrator}:*"]
        Condition = { ArnEquals = { "ecs:cluster" = aws_ecs_cluster.this.arn } }
      },
      {
        Sid      = "WatchTasks"
        Effect   = "Allow"
        Action   = "ecs:DescribeTasks"
        Resource = "arn:aws:ecs:${var.region}:${var.account_id}:task/${local.name}/*"
      },
    ]
  }
}

resource "aws_iam_role" "deploy" {
  for_each = local.deploy_roles

  name                 = each.value.name
  max_session_duration = 3600

  # Only a job in the protected environment qualifies, and only for the main branch. The branch is pinned here
  # too because the environment's own branch rule can be changed in the repository's settings. GitHub names both in
  # the subject only once the repository is set to, as infra/README.md describes.
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.github_repository}:ref:refs/heads/main:environment:${each.value.environment}"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  for_each = local.deploy_roles

  name = "deploy"
  role = aws_iam_role.deploy[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(local.deploy_statements[each.key], [
      {
        # These two calls cannot be limited to one task definition; PassRole below limits what a new one can do.
        Sid      = "RegisterTaskDefinitions"
        Effect   = "Allow"
        Action   = ["ecs:RegisterTaskDefinition", "ecs:DescribeTaskDefinition"]
        Resource = "*"
      },
      {
        Sid    = "HandOverTaskRoles"
        Effect = "Allow"
        Action = "iam:PassRole"
        Resource = concat(
          [for task in each.value.tasks : local.role_arn[task]],
          [for name in each.value.execution_roles : "arn:aws:iam::${var.account_id}:role/${local.name}-${name}"],
        )
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      },
    ])
  })
}

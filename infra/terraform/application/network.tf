# There is no route from any task or the database to the internet: tasks reach the cloud services they need
# through private endpoints. Only the load balancers and the public side of the media servers have public addresses.
resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = local.name }
}

resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
}

locals {
  subnet_tiers = merge(
    { public = 0, tasks = 1, database = 2 },
    var.media == null ? {} : { media = 3, relay = 4 },
  )
  subnets = merge([
    for tier, offset in local.subnet_tiers : {
      for index, zone in var.availability_zones : "${tier}-${index}" => {
        tier = tier
        zone = zone
        cidr = cidrsubnet(var.vpc_cidr, 8, offset * 10 + index)
      }
    }
  ]...)
  subnet_ids = {
    for tier in keys(local.subnet_tiers) : tier => [
      for index in range(length(var.availability_zones)) : aws_subnet.this["${tier}-${index}"].id
    ]
  }
}

resource "aws_subnet" "this" {
  for_each = local.subnets

  vpc_id                  = aws_vpc.this.id
  availability_zone       = each.value.zone
  cidr_block              = each.value.cidr
  map_public_ip_on_launch = false

  tags = { Name = "${local.name}-${each.key}" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = { Name = local.name }
}

resource "aws_route_table" "this" {
  for_each = local.subnet_tiers

  vpc_id = aws_vpc.this.id

  tags = { Name = "${local.name}-${each.key}" }
}

resource "aws_route" "public" {
  route_table_id         = aws_route_table.this["public"].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route" "relay" {
  count = var.media == null ? 0 : 1

  route_table_id         = aws_route_table.this["relay"].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "this" {
  for_each = local.subnets

  subnet_id      = aws_subnet.this[each.key].id
  route_table_id = aws_route_table.this[each.value.tier].id
}

# Reaches only our own buckets and the one the image layers are served from.
resource "aws_vpc_endpoint" "storage" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.this["tasks"].id]

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "OwnBuckets"
        Effect    = "Allow"
        Principal = "*"
        Action = [
          "s3:GetObject", "s3:PutObject", "s3:PutObjectRetention", "s3:DeleteObject", "s3:DeleteObjectVersion",
          "s3:AbortMultipartUpload", "s3:ListBucket", "s3:ListBucketVersions"
        ]
        Resource = flatten([
          for arn in concat(
            [
              for purpose in concat(["quarantine", "clean", "exports"], local.recording_purposes) :
              "arn:aws:s3:::${local.bucket_names[purpose]}"
            ],
            [local.audit_bucket_arn, local.control_bucket_arn],
          ) : [arn, "${arn}/*"]
        ])
      },
      {
        Sid       = "ImageLayers"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "arn:aws:s3:::prod-${var.region}-starport-layer-bucket/*"
      },
    ]
  })

  tags = { Name = "${local.name}-storage" }
}

resource "aws_vpc_endpoint" "service" {
  for_each = toset(concat(
    ["ecr.api", "ecr.dkr", "logs", "secretsmanager", "kms", "email"],
    var.account_release_task ? ["ssmmessages"] : [],
  ))

  vpc_id              = aws_vpc.this.id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  subnet_ids          = slice(local.subnet_ids.tasks, 0, var.endpoint_zone_count)
  security_group_ids  = [aws_security_group.endpoints.id]

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OwnAccountOnly"
      Effect    = "Allow"
      Principal = "*"
      Action    = "*"
      Resource  = "*"
      Condition = { StringEquals = { "aws:PrincipalAccount" = var.account_id } }
    }]
  })

  tags = { Name = "${local.name}-${each.key}" }
}

resource "aws_flow_log" "this" {
  vpc_id                   = aws_vpc.this.id
  traffic_type             = "REJECT"
  iam_role_arn             = aws_iam_role.service["flow-logs"].arn
  log_destination          = aws_cloudwatch_log_group.this["network"].arn
  max_aggregation_interval = 600
}

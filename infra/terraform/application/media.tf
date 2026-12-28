# Media servers for calls. They pass on sound and pictures that the browsers have encrypted, and hold no key to them.
#
# Each has two network interfaces. The first is private: the application steers calls through it. The second is
# public and sits in a network namespace of its own on the machine, together with the media server. So whoever makes
# the server send to an address of their choice gets nowhere inside the network: that namespace has no route to it,
# its packet filter, the subnet's rules and the server's own list all refuse it.
locals {
  rtc_host   = "rtc.${var.host_names[0]}"
  relay_host = "turn.${var.host_names[0]}"

  media_ha    = var.media != null && var.media_ha_enabled
  media_nodes = { for index in range(var.media == null ? 0 : local.media_ha ? 2 : 1) : tostring(index) => var.availability_zones[index] }

  media_ports  = { control = 7880, media_tcp = 7881, media_udp = 7882, turn_udp = 3478, turn_tls = 5349 }
  relay_range  = { from = 30000, to = 40000 }
  webhook_port = 8443
  store_port   = 6379

  private_ranges = [
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10",
  ]
  denied_peers = concat(local.private_ranges, ["::1/128", "fc00::/7", "fe80::/10"])

  # Both ends of the only link between the two namespaces of a machine. No other machine ever sees them.
  media_link = { host = "100.64.255.1", server = "100.64.255.2" }

  relay_cidrs = { for key, subnet in local.subnets : key => subnet.cidr if subnet.tier == "relay" }

  # Each is replaced on the machine, in memory, by the secret it names.
  media_placeholders = merge(
    { for name, secret in local.media_secrets : "__${name}__" => aws_secretsmanager_secret.this[secret].name },
    { for name in local.media_ha ? ["media-state-store-password"] : [] : "__MEDIA_STORE_PASSWORD__" => aws_secretsmanager_secret.this[name].name },
  )

  # The server cannot limit how much one person sends, so the browsers do. What it can refuse is every other codec.
  media_config = {
    for node in keys(local.media_nodes) : node => merge({
      port           = local.media_ports.control
      bind_addresses = [local.media_link.server]
      keys           = { "__MEDIA_API_KEY__" = "__MEDIA_API_SECRET__" }

      rtc = {
        udp_port        = local.media_ports.media_udp
        tcp_port        = local.media_ports.media_tcp
        use_external_ip = false
        node_ip         = aws_eip.media[node].public_ip
        interfaces      = { includes = ["relay0"] }
      }

      room = {
        auto_create          = false
        enable_remote_unmute = false
        enabled_codecs       = [{ mime = "audio/opus" }, { mime = "video/VP8" }]
      }

      turn = {
        enabled           = true
        domain            = local.relay_host
        udp_port          = local.media_ports.turn_udp
        tls_port          = local.media_ports.turn_tls
        external_tls      = true
        relay_range_start = local.relay_range.from
        relay_range_end   = local.relay_range.to
        bind_addresses    = [aws_network_interface.relay[node].private_ip]
        deny_peer_cidrs   = local.denied_peers
      }

      webhook = {
        api_key = "__MEDIA_API_KEY__"
        urls    = ["http://${aws_lb.media[0].dns_name}:${local.webhook_port}/internal/v1/media/webhook"]
      }

      # Without it someone removed from a call could return with the token they still hold.
      token_revocation = { enabled = true }

      # Finer levels write the addresses of the people in a call.
      logging = { level = "warn", json = true }
      }, {
      for store in aws_elasticache_replication_group.media : "redis" => {
        address  = "${store.primary_endpoint_address}:${local.store_port}"
        username = "benems-media"
        password = "__MEDIA_STORE_PASSWORD__"
        tls      = { enabled = true, insecure = false, server_name = store.primary_endpoint_address }
      }
    })
  }

  # What leaves or enters the server's namespace other than by the public interface, one address at a time.
  media_forwards = {
    for node in keys(local.media_nodes) : node => merge(
      {
        control = {
          listen = "${aws_network_interface.media[node].private_ip}:${local.media_ports.control}"
          target = "${local.media_link.server}:${local.media_ports.control}"
        }
        webhook = {
          listen = "${local.media_link.host}:${local.webhook_port}"
          target = "${aws_lb.media[0].dns_name}:${local.webhook_port}"
        }
      },
      {
        for store in aws_elasticache_replication_group.media : "store" => {
          listen = "${local.media_link.host}:${local.store_port}"
          target = "${store.primary_endpoint_address}:${local.store_port}"
        }
      },
    )
  }
  forwarded_ports  = concat([local.webhook_port], local.media_ha ? [local.store_port] : [])
  forwarded_names  = concat(aws_lb.media[*].dns_name, aws_elasticache_replication_group.media[*].primary_endpoint_address)
  media_unit_names = concat(["control", "webhook"], local.media_ha ? ["store"] : [])

  media_files = {
    for node in keys(local.media_nodes) : node => merge(
      {
        "/etc/media-server.yaml"                = { mode = "0600", content = yamlencode(local.media_config[node]) }
        "/etc/chrony.conf"                      = { mode = "0644", content = file("${path.module}/media-node/chrony.conf") }
        "/etc/logrotate.d/media"                = { mode = "0644", content = file("${path.module}/media-node/logrotate.conf") }
        "/usr/local/sbin/media-clock"           = { mode = "0755", content = file("${path.module}/media-node/clock.sh") }
        "/etc/systemd/system/media-clock.timer" = { mode = "0644", content = file("${path.module}/media-node/media-clock.timer") }
        "/etc/systemd/system/media-clock.service" = {
          mode    = "0644"
          content = templatefile("${path.module}/media-node/media-clock.service.tftpl", { node = node })
        }
        "/etc/systemd/system/media-config.service"  = { mode = "0644", content = file("${path.module}/media-node/media-config.service") }
        "/etc/systemd/system/media-network.service" = { mode = "0644", content = file("${path.module}/media-node/media-network.service") }
        "/etc/systemd/system/media-server.service"  = { mode = "0644", content = file("${path.module}/media-node/media-server.service") }
        "/etc/netns/turn-relay/hosts" = {
          mode    = "0644"
          content = "127.0.0.1 localhost\n${local.media_link.host} ${join(" ", local.forwarded_names)}\n"
        }
        "/etc/media-logs.json" = {
          mode = "0644"
          content = jsonencode({
            logs = { logs_collected = { files = { collect_list = [
              for name in ["server", "clock"] : {
                file_path       = "/var/log/media/${name}.log"
                log_group_name  = aws_cloudwatch_log_group.this["media"].name
                log_stream_name = "{instance_id}-${name}"
              }
            ] } } }
          })
        }
        "/usr/local/sbin/media-config" = {
          mode = "0755"
          content = templatefile("${path.module}/media-node/config.sh.tftpl", {
            region  = var.region
            secrets = local.media_placeholders
          })
        }
        "/usr/local/sbin/media-network" = {
          mode = "0755"
          content = templatefile("${path.module}/media-node/network.sh.tftpl", {
            relay_mac         = lower(aws_network_interface.relay[node].mac_address)
            relay_address     = "${aws_network_interface.relay[node].private_ip}/${split("/", local.relay_cidrs["relay-${node}"])[1]}"
            relay_gateway     = cidrhost(local.relay_cidrs["relay-${node}"], 1)
            other_relay_cidrs = [for key, cidr in local.relay_cidrs : cidr if key != "relay-${node}"]
            private_ranges    = local.private_ranges
            host_address      = local.media_link.host
            server_address    = local.media_link.server
          })
        }
        "/etc/nftables/media-host.nft" = {
          mode = "0644"
          content = templatefile("${path.module}/media-node/host.nft.tftpl", {
            server_address  = local.media_link.server
            forwarded_ports = local.forwarded_ports
            control_port    = local.media_ports.control
          })
        }
        "/etc/nftables/media-relay.nft" = {
          mode = "0644"
          content = templatefile("${path.module}/media-node/relay.nft.tftpl", {
            private_ranges  = local.private_ranges
            relay_cidrs     = values(local.relay_cidrs)
            host_address    = local.media_link.host
            forwarded_ports = local.forwarded_ports
            ports           = local.media_ports
          })
        }
      },
      {
        for name, forward in local.media_forwards[node] : "/etc/systemd/system/media-forward-${name}.socket" => {
          mode    = "0644"
          content = templatefile("${path.module}/media-node/forward.socket.tftpl", forward)
        }
      },
      {
        for name, forward in local.media_forwards[node] : "/etc/systemd/system/media-forward-${name}.service" => {
          mode    = "0644"
          content = templatefile("${path.module}/media-node/forward.service.tftpl", merge(forward, { name = "media-forward-${name}" }))
        }
      },
    )
  }

  media_user_data = {
    for node, files in local.media_files : node => join("\n", ["#cloud-config", yamlencode({
      write_files = [
        for path, file in files : { path = path, permissions = file.mode, owner = "root:root", content = file.content }
      ]
      runcmd = [
        ["install", "-d", "-m", "0750", "/var/log/media"],
        ["systemctl", "daemon-reload"],
        ["systemctl", "restart", "chronyd.service"],
        concat(
          ["systemctl", "enable", "--now", "media-network.service", "media-config.service"],
          [for name in local.media_unit_names : "media-forward-${name}.socket"],
          ["media-server.service", "media-clock.timer"],
        ),
        [
          "/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl", "-a", "fetch-config", "-m", "ec2", "-s",
          "-c", "file:/etc/media-logs.json",
        ],
      ]
    })])
  }
}

# The interfaces outlive the machines, so that a new machine has the addresses the load balancers and browsers know.
resource "aws_network_interface" "media" {
  for_each = local.media_nodes

  description     = "Private side of media server ${each.key}"
  subnet_id       = aws_subnet.this["media-${each.key}"].id
  security_groups = [aws_security_group.media[0].id]

  tags = { Name = "${local.name}-media-${each.key}" }
}

resource "aws_network_interface" "relay" {
  for_each = local.media_nodes

  description     = "Public side of media server ${each.key}"
  subnet_id       = aws_subnet.this["relay-${each.key}"].id
  security_groups = [aws_security_group.media_relay[0].id]

  tags = { Name = "${local.name}-relay-${each.key}" }
}

resource "aws_eip" "media" {
  #checkov:skip=CKV2_AWS_19:It belongs to a network interface that is handed from one machine to the next.
  for_each = local.media_nodes

  domain            = "vpc"
  network_interface = aws_network_interface.relay[each.key].id

  tags = { Name = "${local.name}-relay-${each.key}" }

  depends_on = [aws_internet_gateway.this]
}

# A role of its own, because the disks' key names it and the account's shared one may not exist yet.
resource "aws_iam_service_linked_role" "media" {
  count = var.media == null ? 0 : 1

  aws_service_name = "autoscaling.amazonaws.com"
  custom_suffix    = "${local.name}-media"
  description      = "Starts the media servers"
}

resource "aws_kms_key" "media" {
  count = var.media == null ? 0 : 1

  description             = "${local.name} media servers"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.key_administration,
      {
        Sid       = "EncryptDisks"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_service_linked_role.media[0].arn }
        Action    = local.use_key
        Resource  = "*"
      },
      {
        Sid       = "AttachDisks"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_service_linked_role.media[0].arn }
        Action    = "kms:CreateGrant"
        Resource  = "*"
        Condition = { Bool = { "kms:GrantIsForAWSResource" = "true" } }
      },
    ]
  })
}

resource "aws_kms_alias" "media" {
  count = var.media == null ? 0 : 1

  name          = "alias/${local.name}-media"
  target_key_id = aws_kms_key.media[0].key_id
}

resource "aws_iam_role" "media" {
  count = var.media == null ? 0 : 1

  name = "${local.name}-media"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "media" {
  count = var.media == null ? 0 : 1

  name = "run-media-server"
  role = aws_iam_role.media[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadSecrets"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = [for name in keys(local.media_secret_names) : aws_secretsmanager_secret.this[name].arn]
      },
      {
        Sid       = "DecryptSecrets"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = aws_kms_key.this["operations"].arn
        Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com" } }
      },
      {
        Sid      = "WriteLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:DescribeLogStreams", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.this["media"].arn}:*"
      },
    ]
  })
}

resource "aws_iam_instance_profile" "media" {
  count = var.media == null ? 0 : 1

  name = "${local.name}-media"
  role = aws_iam_role.media[0].name
}

resource "aws_launch_template" "media" {
  for_each = local.media_nodes

  name                   = "${local.name}-media-${each.key}"
  description            = "Media server ${each.key}"
  image_id               = var.media.image_id
  instance_type          = local.media_ha ? "c7g.large" : "t4g.medium"
  update_default_version = true
  user_data              = base64encode(local.media_user_data[each.key])

  iam_instance_profile {
    arn = aws_iam_instance_profile.media[0].arn
  }

  # One hop reaches the machine itself and no namespace behind it.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  monitoring {
    enabled = true
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_type           = "gp3"
      volume_size           = 20
      encrypted             = true
      kms_key_id            = aws_kms_key.media[0].arn
      delete_on_termination = true
    }
  }

  network_interfaces {
    device_index         = 0
    network_interface_id = aws_network_interface.media[each.key].id
  }

  network_interfaces {
    device_index         = 1
    network_interface_id = aws_network_interface.relay[each.key].id
  }

  tag_specifications {
    resource_type = "volume"
    tags          = { Name = "${local.name}-media-${each.key}" }
  }
}

# One group for each machine, because its interfaces fit no other. The groups replace a machine that stops; a changed
# template waits until someone replaces the machine, because that ends the calls on it.
resource "aws_autoscaling_group" "media" {
  for_each = local.media_nodes

  name                    = "${local.name}-media-${each.key}"
  availability_zones      = [each.value]
  min_size                = var.maintenance ? 0 : 1
  max_size                = 1
  desired_capacity        = var.maintenance ? 0 : 1
  health_check_type       = "EC2"
  service_linked_role_arn = aws_iam_service_linked_role.media[0].arn

  launch_template {
    id      = aws_launch_template.media[each.key].id
    version = aws_launch_template.media[each.key].latest_version
  }

  tag {
    key                 = "Name"
    value               = "${local.name}-media-${each.key}"
    propagate_at_launch = true
  }

  depends_on = [
    aws_iam_role_policy.media, aws_kms_key.media, aws_eip.media, aws_vpc_endpoint.service,
    aws_vpc_security_group_egress_rule.media_to_endpoints, aws_vpc_security_group_ingress_rule.endpoints_from_media,
  ]
}

resource "aws_elasticache_subnet_group" "media" {
  count = local.media_ha ? 1 : 0

  name        = "${local.name}-media"
  description = "State store of the media servers"
  subnet_ids  = local.subnet_ids.media
}

# Which call runs on which server, and nothing that has to outlive a call, so there are no backups.
resource "aws_elasticache_replication_group" "media" {
  count = local.media_ha ? 1 : 0

  replication_group_id       = "${local.name}-media"
  description                = "State store of the media servers"
  engine                     = "valkey"
  engine_version             = "8.0"
  node_type                  = "cache.t4g.micro"
  port                       = local.store_port
  num_cache_clusters         = 2
  automatic_failover_enabled = true
  multi_az_enabled           = true
  auto_minor_version_upgrade = true
  subnet_group_name          = aws_elasticache_subnet_group.media[0].name
  security_group_ids         = [aws_security_group.media_store[0].id]

  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.media[0].arn
  transit_encryption_enabled = true

  # Made by hand, because a password given here would be kept in the state.
  user_group_ids = [var.media.state_store_user_group_id]
}

# For the service that writes recordings. It can add one and read none, and nothing else can add any.
resource "aws_iam_role" "calls_egress" {
  count = var.enable_governance_recording ? 1 : 0

  name = "${local.name}-calls-egress"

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

resource "aws_iam_role_policy" "calls_egress" {
  count = var.enable_governance_recording ? 1 : 0

  name = "store-recordings"
  role = aws_iam_role.calls_egress[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "StoreRecordings"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = "${local.bucket_arns.call_recordings}/*"
      },
      {
        # An upload in parts has to open its own parts again.
        Sid       = "RecordingsKey"
        Effect    = "Allow"
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = aws_kms_key.this["recordings"].arn
        Condition = local.through_storage
      },
    ]
  })
}

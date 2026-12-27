# Checks the rules calls depend on, with a stand-in for the cloud provider: no account is contacted.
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
      dns_name   = "example.elb.af-south-1.amazonaws.com"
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
  mock_resource "aws_network_interface" {
    defaults = {
      id          = "eni-00000000000000000"
      private_ip  = "10.20.40.9"
      mac_address = "02:00:00:00:00:01"
    }
  }
  mock_resource "aws_eip" {
    defaults = { public_ip = "203.0.113.10" }
  }
  mock_resource "aws_iam_service_linked_role" {
    defaults = { arn = "arn:aws:iam::111111111111:role/aws-service-role/autoscaling.amazonaws.com/example" }
  }
  mock_resource "aws_iam_instance_profile" {
    defaults = { arn = "arn:aws:iam::111111111111:instance-profile/example" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-00000000000000000", latest_version = 1 }
  }
  mock_resource "aws_elasticache_replication_group" {
    defaults = { primary_endpoint_address = "master.example.afs1.cache.amazonaws.com" }
  }
}

# Ids that rules are compared by have to be known and different before anything exists
override_resource {
  target          = aws_route_table.this["tasks"]
  override_during = plan
  values          = { id = "rtb-tasks" }
}

override_resource {
  target          = aws_route_table.this["media"]
  override_during = plan
  values          = { id = "rtb-media" }
}

override_resource {
  target          = aws_route_table.this["relay"]
  override_during = plan
  values          = { id = "rtb-relay" }
}

override_resource {
  target          = aws_security_group.media
  override_during = plan
  values          = { id = "sg-media" }
}

override_resource {
  target          = aws_security_group.media_relay
  override_during = plan
  values          = { id = "sg-media-relay" }
}

override_resource {
  target          = aws_security_group.relay_balancer
  override_during = plan
  values          = { id = "sg-relay-balancer" }
}

override_resource {
  target          = aws_security_group.media_balancer
  override_during = plan
  values          = { id = "sg-media-balancer" }
}

override_resource {
  target          = aws_security_group.call_webhook
  override_during = plan
  values          = { id = "sg-call-webhook" }
}

override_resource {
  target          = aws_security_group.media_store
  override_during = plan
  values          = { id = "sg-media-store" }
}

override_resource {
  target          = aws_security_group.load_balancer
  override_during = plan
  values          = { id = "sg-load-balancer" }
}

override_resource {
  target          = aws_security_group.web
  override_during = plan
  values          = { id = "sg-web" }
}

override_resource {
  target          = aws_security_group.tasks
  override_during = plan
  values          = { id = "sg-tasks" }
}

override_resource {
  target          = aws_security_group.endpoints
  override_during = plan
  values          = { id = "sg-endpoints" }
}

override_resource {
  target          = aws_security_group.database
  override_during = plan
  values          = { id = "sg-database" }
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

run "no_calls_unless_asked_for" {
  command = plan

  assert {
    condition = (
      length(aws_autoscaling_group.media) == 0 && length(aws_launch_template.media) == 0 &&
      length(aws_network_interface.media) == 0 && length(aws_network_interface.relay) == 0 && length(aws_eip.media) == 0 &&
      length(aws_lb.media) == 0 && length(aws_lb.relay) == 0 && length(aws_lb_target_group.media) == 0 &&
      length(aws_lb_listener_rule.call_signal) == 0 && length(aws_elasticache_replication_group.media) == 0 &&
      length(aws_vpc_security_group_ingress_rule.media) == 0 && length(aws_vpc_security_group_ingress_rule.relay) == 0 &&
      length(aws_network_acl_rule.relay_public) == 0 && length(aws_network_acl_rule.relay_refusals) == 0 &&
      length(aws_kms_key.media) == 0 && length(aws_iam_role.media) == 0 && length(aws_subnet.this) == 6
    )
    error_message = "Without media there must be no media server and nothing that belongs to one."
  }

  assert {
    condition = (
      !contains(keys(aws_ecs_service.this), "call-webhook") && !contains(keys(aws_ecs_service.this), "call-watcher") &&
      !contains(keys(aws_secretsmanager_secret.this), "media-api-secret")
    )
    error_message = "Without media there is nobody to hear and nothing to watch."
  }

  assert {
    condition = alltrue([
      for task in aws_ecs_task_definition.this : length(setintersection(
        ["MEDIA_API_URL", "CALL_RECORDINGS_BUCKET", "CALL_RECORDINGS_KMS_KEY_ID"],
        jsondecode(task.container_definitions)[0].environment[*].name,
        )) == 0 && alltrue([
        for v in jsondecode(task.container_definitions)[0].environment :
        v.value == "false" if contains(["ENABLE_GOVERNANCE_RECORDING", "CALLS_TURN_AUDIO_ONLY"], v.name)
      ])
    ])
    error_message = "Without media the server must be told of no media server and no recordings."
  }

  assert {
    condition = (
      !contains(keys(local.file_buckets), "call_recordings") && !contains(keys(aws_kms_key.this), "recordings") &&
      !contains(keys(local.role_arn), "calls_egress") && length(aws_iam_role.calls_egress) == 0 &&
      !strcontains(aws_iam_role_policy.task["documents"].policy, "recordings")
    )
    error_message = "Nothing for recordings may exist until someone decides that meetings are recorded."
  }
}

run "one_small_server" {
  command = plan

  variables {
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  assert {
    condition = (
      length(aws_autoscaling_group.media) == 1 && aws_launch_template.media["0"].instance_type == "t4g.medium" &&
      aws_autoscaling_group.media["0"].desired_capacity == 1 && aws_autoscaling_group.media["0"].max_size == 1 &&
      length(aws_elasticache_replication_group.media) == 0 && !contains(keys(aws_secretsmanager_secret.this), "media-state-store-password")
    )
    error_message = "A pilot is one small server without a state store."
  }

  assert {
    condition = alltrue([
      for template in aws_launch_template.media : (
        template.metadata_options[0].http_tokens == "required" && template.metadata_options[0].http_put_response_hop_limit == 1 &&
        tobool(template.block_device_mappings[0].ebs[0].encrypted) && template.block_device_mappings[0].ebs[0].volume_type == "gp3" &&
        template.block_device_mappings[0].ebs[0].kms_key_id == aws_kms_key.media[0].arn
      )
    ])
    error_message = "The machine's credentials stay out of reach of the public side, and its disk is encrypted with our key."
  }

  assert {
    condition = (
      aws_lb.relay[0].enable_deletion_protection && aws_lb.relay[0].access_logs[0].enabled && !aws_lb.relay[0].internal &&
      aws_lb.media[0].enable_deletion_protection && aws_lb.media[0].access_logs[0].enabled && aws_lb.media[0].internal &&
      aws_lb_listener.relay[0].port == 443 && aws_lb_listener.relay[0].protocol == "TLS" &&
      startswith(aws_lb_listener.relay[0].ssl_policy, "ELBSecurityPolicy-TLS13-1-2") && aws_lb_target_group.media["call-relay"].port == 5349
    )
    error_message = "Both balancers are protected and logged, and only the relay's is public, on the encrypted port."
  }

  assert {
    condition = alltrue([
      for prefix in ["relay-load-balancer", "media-load-balancer"] :
      strcontains(module.logs.policy, "/${prefix}/AWSLogs/111111111111/*")
    ])
    error_message = "A balancer that cannot write its log cannot be created."
  }

  assert {
    condition = toset(flatten([
      for condition in aws_lb_listener_rule.call_signal[0].condition : [for pattern in condition.path_pattern : tolist(pattern.values)]
      ])) == toset(["/rtc", "/rtc/*"]) && toset(flatten([
      for condition in aws_lb_listener_rule.call_signal[0].condition : [for header in condition.host_header : tolist(header.values)]
    ])) == toset(["rtc.app.example.org"])
    error_message = "Browsers may join a call, and must not reach the interface that ends calls and removes people."
  }

  assert {
    condition     = length(local.media_user_data["0"]) < 15500
    error_message = "The cloud provider takes at most 16 KB of start-up instructions."
  }
}

run "the_public_side_reaches_nothing_private" {
  command = plan

  variables {
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  assert {
    condition = toset(one([
      for file in yamldecode(base64decode(aws_launch_template.media["0"].user_data)).write_files :
      yamldecode(file.content).turn.deny_peer_cidrs if file.path == "/etc/media-server.yaml"
      ])) == toset([
      "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10",
      "::1/128", "fc00::/7", "fe80::/10",
    ])
    error_message = "The relay must refuse every private, local and shared range."
  }

  assert {
    condition = alltrue([
      for range in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10"] : alltrue([
        for path, text in {
          "/etc/nftables/media-relay.nft" = range
          "/usr/local/sbin/media-network" = "ip route add unreachable '${range}'"
          } : anytrue([
            for file in yamldecode(base64decode(aws_launch_template.media["0"].user_data)).write_files :
            strcontains(file.content, text) if file.path == path
        ])
      ])
    ])
    error_message = "The machine itself must have neither a route nor an opening from its public side to a private range."
  }

  assert {
    condition = alltrue([
      for range in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8", "100.64.0.0/10"] : length([
        for rule in aws_network_acl_rule.relay_refusals : rule
        if rule.cidr_block == range && rule.rule_action == "deny" && rule.protocol == "-1" && rule.rule_number < min([
          for public in aws_network_acl_rule.relay_public : public.rule_number
        ]...)
      ]) == 2
    ])
    error_message = "The subnet must refuse each private range, both ways, before it allows anything public."
  }

  assert {
    condition = alltrue([
      for rule in aws_network_acl_rule.relay_neighbours : contains(["10.20.40.0/24", "10.20.41.0/24"], rule.cidr_block)
    ])
    error_message = "Only the subnets shared with the balancer are exempt from that."
  }

  assert {
    condition = (
      alltrue([for path in local.media_paths : path.from != "media_relay"]) &&
      aws_vpc_security_group_egress_rule.relay[0].ip_protocol == "udp" &&
      aws_vpc_security_group_egress_rule.relay[0].referenced_security_group_id == null
    )
    error_message = "The public side sends sound and pictures only, and may open no connection inside the network."
  }

  assert {
    condition = (
      !contains(aws_vpc_endpoint.storage.route_table_ids, aws_route_table.this["relay"].id) &&
      !contains(aws_vpc_endpoint.storage.route_table_ids, aws_route_table.this["media"].id) &&
      aws_route.relay[0].destination_cidr_block == "0.0.0.0/0"
    )
    error_message = "Neither side of a media server may have a route to file storage."
  }
}

run "the_private_side_reaches_no_data" {
  command = plan

  variables {
    media_ha_enabled = true
    media = {
      image_id                  = "ami-00000000000000000"
      certificate_arn           = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
      state_store_user_group_id = "benems-media"
    }
  }

  assert {
    condition = toset([
      for rule in concat(values(aws_vpc_security_group_egress_rule.media), aws_vpc_security_group_egress_rule.media_to_endpoints) :
      tostring(rule.from_port) if rule.security_group_id == aws_security_group.media[0].id
    ]) == toset(["443", "6379", "8443"])
    error_message = "A media server may reach the service endpoints, its state store and the task that hears it, and nothing else."
  }

  assert {
    condition = alltrue([
      for rule in concat(
        values(aws_vpc_security_group_egress_rule.media), aws_vpc_security_group_egress_rule.media_to_endpoints,
        values(aws_vpc_security_group_ingress_rule.media), values(aws_vpc_security_group_ingress_rule.relay),
        ) : (
        rule.prefix_list_id == null && rule.from_port == rule.to_port && rule.from_port != 5432 &&
        rule.security_group_id != aws_security_group.database.id
      )
    ])
    error_message = "There must be no way between a media server and the database or file storage."
  }

  assert {
    condition = alltrue([
      for action in ["s3:", "rds", "ecs:", "sts:", "ec2:"] : !strcontains(aws_iam_role_policy.media[0].policy, action)
    ])
    error_message = "A media server may read its own secrets and write its log, and nothing else."
  }

  assert {
    condition = alltrue([
      for template in aws_launch_template.media : alltrue([
        for marker in ["__MEDIA_API_KEY__", "__MEDIA_API_SECRET__", "__MEDIA_STORE_PASSWORD__"] :
        strcontains(base64decode(template.user_data), marker)
      ])
    ])
    error_message = "The start-up instructions name the secrets and never hold them."
  }
}

run "a_server_in_each_zone" {
  command = plan

  variables {
    media_ha_enabled = true
    media = {
      image_id                  = "ami-00000000000000000"
      certificate_arn           = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
      state_store_user_group_id = "benems-media"
    }
  }

  assert {
    condition = (
      length(aws_autoscaling_group.media) == 2 &&
      alltrue([for template in aws_launch_template.media : template.instance_type == "c7g.large"]) &&
      toset(flatten([for group in aws_autoscaling_group.media : tolist(group.availability_zones)])) == toset(["af-south-1a", "af-south-1b"])
    )
    error_message = "Each zone needs a server of its own."
  }

  assert {
    condition = (
      aws_elasticache_replication_group.media[0].engine == "valkey" &&
      aws_elasticache_replication_group.media[0].multi_az_enabled &&
      aws_elasticache_replication_group.media[0].automatic_failover_enabled &&
      tobool(aws_elasticache_replication_group.media[0].at_rest_encryption_enabled) &&
      aws_elasticache_replication_group.media[0].transit_encryption_enabled &&
      aws_elasticache_replication_group.media[0].kms_key_id == aws_kms_key.media[0].arn
    )
    error_message = "The state store must be encrypted and survive the loss of a zone."
  }

  assert {
    condition = alltrue([
      for node in ["0", "1"] : local.media_config[node].redis.tls == {
        enabled = true, insecure = false, server_name = "master.example.afs1.cache.amazonaws.com"
      }
    ])
    error_message = "A media server must check whom it gives the password of the state store."
  }

  assert {
    condition     = alltrue([for data in local.media_user_data : length(data) < 15500])
    error_message = "The cloud provider takes at most 16 KB of start-up instructions."
  }
}

run "rules_of_every_call" {
  command = plan

  variables {
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  assert {
    condition = (
      !local.media_config["0"].room.auto_create && !local.media_config["0"].room.enable_remote_unmute &&
      local.media_config["0"].room.enabled_codecs[*].mime == ["audio/opus", "video/VP8"] &&
      local.media_config["0"].token_revocation.enabled && local.media_config["0"].turn.external_tls &&
      local.media_config["0"].turn.domain == "turn.app.example.org" && !local.media_config["0"].rtc.use_external_ip
    )
    error_message = "Only the server opens a call, nobody's microphone is opened for them, and a removed person stays out."
  }

  assert {
    condition = local.media_config["0"].webhook.urls == [
      "http://example.elb.af-south-1.amazonaws.com:8443/internal/v1/media/webhook",
    ]
    error_message = "Notices go to the private address only."
  }

  assert {
    condition     = strcontains(local.media_files["0"]["/etc/chrony.conf"].content, "server 169.254.169.123 ")
    error_message = "The clock must follow the cloud provider's own."
  }
}

run "tasks_that_belong_to_calls" {
  command = plan

  variables {
    calls_turn_audio_only = true
    account_release_task  = true
    live_signals          = { security_group_id = "sg-00000000000000000" }
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  assert {
    condition = (
      local.media_targets["call-webhook"].balancer == "private" && contains(keys(aws_lb_listener.media), "call-webhook") &&
      alltrue([for path in local.media_paths : path.from == "media_balancer" if path.to == "call_webhook"]) &&
      jsondecode(aws_ecs_task_definition.this["call-webhook"].container_definitions)[0].portMappings[0].containerPort == 8443
    )
    error_message = "The task that hears notices must be reachable through the private balancer only."
  }

  assert {
    condition = (
      aws_lb_target_group.media["call-webhook"].health_check[0].path == "/internal/health" &&
      local.tasks["call-webhook"].environment.ALLOWED_HOSTS == "example.elb.af-south-1.amazonaws.com" &&
      contains(local.tasks["call-webhook"].command, "config.internal_wsgi:application")
    )
    error_message = "That task answers under the private name, with a server of its own."
  }

  assert {
    condition = (
      aws_ecs_service.this["call-watcher"].desired_count == 1 &&
      length(jsondecode(aws_ecs_task_definition.this["call-watcher"].container_definitions)[0].portMappings) == 0 &&
      strcontains(aws_cloudwatch_event_rule.failed_task["waiting"].event_pattern, "benems-production-call-watcher:")
    )
    error_message = "One watcher runs, serves nobody, and raises an alarm when it fails."
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.call_watch["call-watcher"].treat_missing_data == "breaching" &&
      aws_cloudwatch_metric_alarm.call_watch["call-watcher"].comparison_operator == "LessThanThreshold" &&
      strcontains(aws_cloudwatch_log_metric_filter.call_watch["call-watcher"].pattern, "call_watch_alive")
    )
    error_message = "A watcher that says nothing must raise an alarm."
  }

  assert {
    condition = (
      aws_ecs_service.this["web"].deployment_maximum_percent == 150 &&
      aws_ecs_service.this["call-watcher"].deployment_maximum_percent == 200
    )
    error_message = "A deployment must not double the web tasks, whose database connections are counted, and must still be able to replace a single task."
  }

  assert {
    condition = alltrue([
      for role in ["web", "documents", "operations", "call-webhook", "call-watcher"] : anytrue([
        for v in jsondecode(aws_ecs_task_definition.this[role].container_definitions)[0].environment :
        v.name == "MEDIA_API_URL" && v.value == "http://example.elb.af-south-1.amazonaws.com:7880"
      ]) && local.task_secrets[role].MEDIA_API_SECRET == "media-api-secret"
    ])
    error_message = "Every task that can end someone's access must be able to take them out of a call."
  }

  assert {
    condition = alltrue([
      for role in ["migrator", "drill", "release", "socket"] : (
        !contains(keys(local.task_secrets[role]), "MEDIA_API_SECRET") &&
        !contains(jsondecode(aws_ecs_task_definition.this[role].container_definitions)[0].environment[*].name, "MEDIA_API_URL")
      )
    ])
    error_message = "A task that ends nobody's access may not reach a real call."
  }

  assert {
    condition = alltrue([
      for name, value in { RTC_HOST = "rtc.app.example.org", CALLS_TURN_AUDIO_ONLY = "true" } : anytrue([
        for v in jsondecode(aws_ecs_task_definition.this["web"].container_definitions)[0].environment : v.name == name && v.value == value
      ])
    ])
    error_message = "The server must know where calls are and whether pictures are switched off."
  }

  assert {
    condition     = !contains(keys(aws_iam_role_policy.task), "call-webhook") && !contains(keys(aws_iam_role_policy.task), "call-watcher")
    error_message = "Neither task needs any right in the cloud account."
  }
}

run "watches_calls" {
  command = plan

  variables {
    media_ha_enabled = true
    media = {
      image_id                  = "ami-00000000000000000"
      certificate_arn           = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
      state_store_user_group_id = "benems-media"
    }
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.media_egress["hour"].threshold == 20000000000 &&
      abs(aws_cloudwatch_metric_alarm.media_egress["day"].threshold * var.media_egress_price_per_gb / 1000000000 - 50) < 0.01
    )
    error_message = "The alarms for traffic sound at 20 GB in an hour and at 50 US dollars in a day."
  }

  assert {
    condition = alltrue([
      for alarm in aws_cloudwatch_metric_alarm.media_egress : length([for query in alarm.metric_query : query if length(query.metric) == 1]) == 2
    ])
    error_message = "The traffic of every media server counts."
  }

  assert {
    condition = length(aws_cloudwatch_metric_alarm.media_clock) == 2 && alltrue([
      for alarm in aws_cloudwatch_metric_alarm.media_clock :
      alarm.threshold == 500 && alarm.comparison_operator == "GreaterThanThreshold" && alarm.treat_missing_data == "breaching"
    ])
    error_message = "A clock over half a second off must raise the alarm, and so must one nobody hears from."
  }

  assert {
    condition = alltrue([
      for name in ["call-signal", "call-control", "call-relay", "call-webhook"] : contains(keys(aws_cloudwatch_metric_alarm.this), "unhealthy-${name}")
    ])
    error_message = "Each way into a call must raise the alarm when it stops answering."
  }
}

run "stops_with_the_rest_for_a_restore" {
  command = plan

  variables {
    maintenance = true
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  assert {
    condition = (
      aws_autoscaling_group.media["0"].desired_capacity == 0 && aws_autoscaling_group.media["0"].min_size == 0 &&
      aws_ecs_service.this["call-watcher"].desired_count == 0
    )
    error_message = "No call may go on while nobody watches who may be in it."
  }
}

run "recordings_only_when_enabled" {
  command = plan

  variables {
    enable_governance_recording = true
  }

  assert {
    condition = (
      local.file_buckets.call_recordings.expire_after_days == null && local.file_buckets.call_recordings.previous_versions_days == 7 &&
      local.file_buckets.call_recordings.kms_key == "recordings" && contains(keys(aws_kms_key.this), "recordings") &&
      local.role_arn["calls_egress"] == "arn:aws:iam::111111111111:role/benems-production-calls-egress" &&
      aws_iam_role.calls_egress[0].name == "benems-production-calls-egress"
    )
    error_message = "Recordings have a key and a writer of their own, and no recording may go by its age."
  }

  assert {
    condition = one([
      for s in jsondecode(module.files["call_recordings"].policy).Statement :
      flatten([s.Condition.ArnNotEquals["aws:PrincipalArn"]]) if s.Sid == "OnlyItsWriterMayWrite"
    ]) == ["arn:aws:iam::111111111111:role/benems-production-calls-egress"]
    error_message = "Nobody but the recorder may add a recording, or replace one."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role_policy.calls_egress[0].policy, "s3:GetObject") &&
      !strcontains(aws_iam_role_policy.task["web"].policy, "recordings") &&
      strcontains(aws_iam_role_policy.task["documents"].policy, "benems-production-recordings-111111111111/*") &&
      strcontains(aws_vpc_endpoint.storage.policy, "benems-production-recordings-111111111111/*")
    )
    error_message = "The recorder reads nothing, the web task never touches a recording, and the documents worker can remove one."
  }

  assert {
    condition = alltrue([
      for name in ["CALL_RECORDINGS_BUCKET", "CALL_RECORDINGS_KMS_KEY_ID"] :
      contains(jsondecode(aws_ecs_task_definition.this["documents"].container_definitions)[0].environment[*].name, name)
    ]) && length(aws_autoscaling_group.media) == 0
    error_message = "The server must know where recordings are, and they do not bring a media server with them."
  }
}

run "limits_requests" {
  command = plan

  assert {
    condition = [
      for name in ["requests-per-address", "sign-in-requests-per-address"] : one([
        for rule in aws_wafv2_web_acl.this.rule : rule.statement[0].rate_based_statement[0].limit if rule.name == name
      ])
    ] == [6000, 300]
    error_message = "A call asks for more than reading does, and signing in keeps its own stricter limit."
  }
}

run "refuses_two_servers_without_a_shared_store" {
  command = plan

  variables {
    media_ha_enabled = true
    media = {
      image_id        = "ami-00000000000000000"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  expect_failures = [var.media_ha_enabled]
}

run "refuses_a_moving_machine_image" {
  command = plan

  variables {
    media = {
      image_id        = "latest"
      certificate_arn = "arn:aws:acm:af-south-1:111111111111:certificate/00000000-0000-0000-0000-000000000001"
    }
  }

  expect_failures = [var.media]
}

# How a call is reached: browsers signal through the application's own load balancer, those behind a strict firewall
# send everything through the relay's, and the application and the media servers talk through a private one.
locals {
  media_targets = {
    for name, target in {
      call-signal  = { balancer = "public", protocol = "HTTP", port = local.media_ports.control, health_path = "/" }
      call-control = { balancer = "private", protocol = "TCP", port = local.media_ports.control, health_path = "/" }
      call-webhook = { balancer = "private", protocol = "TCP", port = local.webhook_port, health_path = "/internal/health" }
      call-relay   = { balancer = "relay", protocol = "TCP", port = local.media_ports.turn_tls, health_path = null }
    } : name => target if var.media != null
  }

  media_balancers = merge(
    { public = aws_lb.this.arn_suffix },
    { for balancer in aws_lb.media : "private" => balancer.arn_suffix },
    { for balancer in aws_lb.relay : "relay" => balancer.arn_suffix },
  )

  # The tasks that hear notices are added by their service.
  media_members = merge([
    for node in keys(local.media_nodes) : {
      "call-signal-${node}"  = { group = "call-signal", address = aws_network_interface.media[node].private_ip }
      "call-control-${node}" = { group = "call-control", address = aws_network_interface.media[node].private_ip }
      "call-relay-${node}"   = { group = "call-relay", address = aws_network_interface.relay[node].private_ip }
    }
  ]...)
}

resource "aws_lb_target_group" "media" {
  #checkov:skip=CKV_AWS_378:Traffic stays inside the private network, between two security groups.
  for_each = local.media_targets

  name                 = "${local.name}-${each.key}"
  vpc_id               = aws_vpc.this.id
  target_type          = "ip"
  protocol             = each.value.protocol
  port                 = each.value.port
  deregistration_delay = 30

  health_check {
    protocol            = each.value.health_path == null ? "TCP" : "HTTP"
    path                = each.value.health_path
    matcher             = each.value.health_path == null ? null : "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_target_group_attachment" "media" {
  for_each = local.media_members

  target_group_arn = aws_lb_target_group.media[each.value.group].arn
  target_id        = each.value.address
  port             = local.media_targets[each.value.group].port
}

resource "aws_lb_listener_certificate" "media" {
  count = var.media == null ? 0 : 1

  listener_arn    = aws_lb_listener.https.arn
  certificate_arn = var.media.certificate_arn
}

# Joining only. The same port also takes orders to end calls and remove people, which must not come from outside.
resource "aws_lb_listener_rule" "call_signal" {
  count = var.media == null ? 0 : 1

  listener_arn = aws_lb_listener.https.arn
  priority     = 4

  condition {
    host_header {
      values = [local.rtc_host]
    }
  }

  condition {
    path_pattern {
      values = ["/rtc", "/rtc/*"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.media["call-signal"].arn
  }
}

resource "aws_lb" "relay" {
  count = var.media == null ? 0 : 1

  name                             = "${local.name}-relay"
  load_balancer_type               = "network"
  internal                         = false
  subnets                          = local.subnet_ids.relay
  security_groups                  = [aws_security_group.relay_balancer[0].id]
  enable_deletion_protection       = true
  enable_cross_zone_load_balancing = true

  access_logs {
    bucket  = module.logs.name
    prefix  = "relay-load-balancer"
    enabled = true
  }
}

resource "aws_lb_listener" "relay" {
  count = var.media == null ? 0 : 1

  load_balancer_arn = aws_lb.relay[0].arn
  port              = 443
  protocol          = "TLS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-Res-2021-06"
  certificate_arn   = var.media.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.media["call-relay"].arn
  }
}

# Passes connections on unchanged. One that reads requests would add X-Forwarded-For, and the server would then take
# the media server for a caller behind a proxy.
resource "aws_lb" "media" {
  count = var.media == null ? 0 : 1

  name                             = "${local.name}-media"
  load_balancer_type               = "network"
  internal                         = true
  subnets                          = local.subnet_ids.media
  security_groups                  = [aws_security_group.media_balancer[0].id]
  enable_deletion_protection       = true
  enable_cross_zone_load_balancing = true

  access_logs {
    bucket  = module.logs.name
    prefix  = "media-load-balancer"
    enabled = true
  }
}

resource "aws_lb_listener" "media" {
  for_each = { for name, target in local.media_targets : name => target.port if target.balancer == "private" }

  load_balancer_arn = aws_lb.media[0].arn
  port              = each.value
  protocol          = "TCP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.media[each.key].arn
  }
}

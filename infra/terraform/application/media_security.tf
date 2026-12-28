resource "aws_security_group" "media" {
  count = var.media == null ? 0 : 1

  name        = "${local.name}-media"
  description = "Private side of the media servers"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "media_relay" {
  count = var.media == null ? 0 : 1

  name        = "${local.name}-media-relay"
  description = "Public side of the media servers"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "relay_balancer" {
  count = var.media == null ? 0 : 1

  name        = "${local.name}-relay-balancer"
  description = "Public entry for calls from behind a strict firewall"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "media_balancer" {
  count = var.media == null ? 0 : 1

  name        = "${local.name}-media-balancer"
  description = "Between the tasks and the media servers, inside the network"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "call_webhook" {
  count = var.media == null ? 0 : 1

  name        = "${local.name}-call-webhook"
  description = "Tasks that hear the notices of the media servers"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "media_store" {
  count = local.media_ha ? 1 : 0

  name        = "${local.name}-media-store"
  description = "State store of the media servers"
  vpc_id      = aws_vpc.this.id
}

locals {
  media_group_ids = merge(
    { load_balancer = aws_security_group.load_balancer.id, tasks = aws_security_group.tasks.id },
    { for group in aws_security_group.media : "media" => group.id },
    { for group in aws_security_group.media_relay : "media_relay" => group.id },
    { for group in aws_security_group.relay_balancer : "relay_balancer" => group.id },
    { for group in aws_security_group.media_balancer : "media_balancer" => group.id },
    { for group in aws_security_group.call_webhook : "call_webhook" => group.id },
    { for group in aws_security_group.media_store : "media_store" => group.id },
  )

  # Who may open a connection to whom. Each becomes a rule on both sides.
  media_paths = {
    for name, path in {
      signal          = { from = "load_balancer", to = "media", port = local.media_ports.control }
      control         = { from = "tasks", to = "media_balancer", port = local.media_ports.control }
      control-to-node = { from = "media_balancer", to = "media", port = local.media_ports.control }
      notice          = { from = "media", to = "media_balancer", port = local.webhook_port }
      notice-to-task  = { from = "media_balancer", to = "call_webhook", port = local.webhook_port }
      relay-to-node   = { from = "relay_balancer", to = "media_relay", port = local.media_ports.turn_tls }
      store           = { from = "media", to = "media_store", port = local.store_port }
    } : name => path if var.media != null && (path.to != "media_store" || local.media_ha)
  }

  relay_entries = {
    for name, entry in {
      media-udp = { protocol = "udp", port = local.media_ports.media_udp }
      media-tcp = { protocol = "tcp", port = local.media_ports.media_tcp }
      turn-udp  = { protocol = "udp", port = local.media_ports.turn_udp }
    } : name => entry if var.media != null
  }
}

resource "aws_vpc_security_group_egress_rule" "media" {
  for_each = local.media_paths

  security_group_id            = local.media_group_ids[each.value.from]
  description                  = "Calls: ${each.key}"
  referenced_security_group_id = local.media_group_ids[each.value.to]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "media" {
  for_each = local.media_paths

  security_group_id            = local.media_group_ids[each.value.to]
  description                  = "Calls: ${each.key}"
  referenced_security_group_id = local.media_group_ids[each.value.from]
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# Secrets and logs. There is no rule to the database or to file storage.
resource "aws_vpc_security_group_egress_rule" "media_to_endpoints" {
  count = var.media == null ? 0 : 1

  security_group_id            = aws_security_group.media[0].id
  description                  = "Private service endpoints"
  referenced_security_group_id = aws_security_group.endpoints.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_ingress_rule" "endpoints_from_media" {
  count = var.media == null ? 0 : 1

  security_group_id            = aws_security_group.endpoints.id
  description                  = "Media servers"
  referenced_security_group_id = aws_security_group.media[0].id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_ingress_rule" "relay_balancer" {
  count = var.media == null ? 0 : 1

  security_group_id = aws_security_group.relay_balancer[0].id
  description       = "Encrypted relay"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_ingress_rule" "relay" {
  for_each = local.relay_entries

  security_group_id = aws_security_group.media_relay[0].id
  description       = "Public ${each.key}"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = each.value.protocol
  from_port         = each.value.port
  to_port           = each.value.port
}

# A security group cannot leave out a range, so the subnet's rules below refuse the private ones.
resource "aws_vpc_security_group_egress_rule" "relay" {
  count = var.media == null ? 0 : 1

  security_group_id = aws_security_group.media_relay[0].id
  description       = "Sound and pictures to the browsers"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "udp"
  from_port         = 1024
  to_port           = 65535
}

resource "aws_network_acl" "relay" {
  #checkov:skip=CKV2_AWS_1:It covers the relay subnets, which the check cannot follow through a list.
  count = var.media == null ? 0 : 1

  vpc_id     = aws_vpc.this.id
  subnet_ids = local.subnet_ids.relay

  tags = { Name = "${local.name}-relay" }
}

locals {
  # The balancer and the servers, which share these subnets, and nobody else in the network.
  relay_neighbours = {
    for rule in setproduct(["in", "out"], range(length(local.relay_cidrs))) : "${rule[0]}-${rule[1]}" => {
      egress = rule[0] == "out", number = 100 + rule[1], cidr = values(local.relay_cidrs)[rule[1]]
    }
  }
  relay_refusals = {
    for rule in setproduct(["in", "out"], range(var.media == null ? 0 : length(local.private_ranges))) : "${rule[0]}-${rule[1]}" => {
      egress = rule[0] == "out", number = 200 + rule[1], cidr = local.private_ranges[rule[1]]
    }
  }
  # Replies need the callers' own ports, because these rules do not know what a reply is.
  relay_public = {
    for name, rule in {
      in-turn-tls  = { egress = false, number = 300, protocol = "tcp", from = 443, to = 443 }
      in-media-tcp = { egress = false, number = 310, protocol = "tcp", from = local.media_ports.media_tcp, to = local.media_ports.media_tcp }
      in-turn-udp  = { egress = false, number = 320, protocol = "udp", from = local.media_ports.turn_udp, to = local.media_ports.turn_udp }
      in-media-udp = { egress = false, number = 330, protocol = "udp", from = local.media_ports.media_udp, to = local.media_ports.media_udp }
      in-relayed   = { egress = false, number = 340, protocol = "udp", from = local.relay_range.from, to = local.relay_range.to }
      out-tcp      = { egress = true, number = 300, protocol = "tcp", from = 1024, to = 65535 }
      out-udp      = { egress = true, number = 310, protocol = "udp", from = 1024, to = 65535 }
    } : name => rule if var.media != null
  }
}

resource "aws_network_acl_rule" "relay_neighbours" {
  for_each = local.relay_neighbours

  network_acl_id = aws_network_acl.relay[0].id
  rule_number    = each.value.number
  egress         = each.value.egress
  rule_action    = "allow"
  protocol       = "tcp"
  cidr_block     = each.value.cidr
  from_port      = 1024
  to_port        = 65535
}

resource "aws_network_acl_rule" "relay_refusals" {
  #checkov:skip=CKV_AWS_352:These rules refuse traffic, so they name every port.
  for_each = local.relay_refusals

  network_acl_id = aws_network_acl.relay[0].id
  rule_number    = each.value.number
  egress         = each.value.egress
  rule_action    = "deny"
  protocol       = "-1"
  cidr_block     = each.value.cidr
}

resource "aws_network_acl_rule" "relay_public" {
  for_each = local.relay_public

  network_acl_id = aws_network_acl.relay[0].id
  rule_number    = each.value.number
  egress         = each.value.egress
  rule_action    = "allow"
  protocol       = each.value.protocol
  cidr_block     = "0.0.0.0/0"
  from_port      = each.value.from
  to_port        = each.value.to
}

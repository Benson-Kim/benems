resource "aws_security_group" "load_balancer" {
  name        = "${local.name}-load-balancer"
  description = "Public entry"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "web" {
  name        = "${local.name}-web"
  description = "Web tasks accept requests from the load balancer only"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "tasks" {
  name        = "${local.name}-tasks"
  description = "What every task may reach"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "endpoints" {
  name        = "${local.name}-endpoints"
  description = "Private service endpoints"
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "database" {
  name        = "${local.name}-database"
  description = "Database server"
  vpc_id      = aws_vpc.this.id
}

resource "aws_vpc_security_group_ingress_rule" "public" {
  #checkov:skip=CKV_AWS_260:Port 80 only redirects to the encrypted address.
  for_each = { https = 443, redirect = 80 }

  security_group_id = aws_security_group.load_balancer.id
  description       = "Public ${each.key}"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

resource "aws_vpc_security_group_egress_rule" "load_balancer_to_web" {
  security_group_id            = aws_security_group.load_balancer.id
  description                  = "Web tasks"
  referenced_security_group_id = aws_security_group.web.id
  ip_protocol                  = "tcp"
  from_port                    = local.web_port
  to_port                      = local.web_port
}

resource "aws_vpc_security_group_ingress_rule" "web_from_load_balancer" {
  security_group_id            = aws_security_group.web.id
  description                  = "Load balancer"
  referenced_security_group_id = aws_security_group.load_balancer.id
  ip_protocol                  = "tcp"
  from_port                    = local.web_port
  to_port                      = local.web_port
}

resource "aws_vpc_security_group_egress_rule" "tasks_to_endpoints" {
  security_group_id            = aws_security_group.tasks.id
  description                  = "Private service endpoints"
  referenced_security_group_id = aws_security_group.endpoints.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_egress_rule" "tasks_to_storage" {
  security_group_id = aws_security_group.tasks.id
  description       = "Object storage"
  prefix_list_id    = aws_vpc_endpoint.storage.prefix_list_id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "tasks_to_database" {
  security_group_id            = aws_security_group.tasks.id
  description                  = "Database"
  referenced_security_group_id = aws_security_group.database.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_egress_rule" "tasks_to_scanner" {
  count = var.malware_scanner == null ? 0 : 1

  security_group_id            = aws_security_group.tasks.id
  description                  = "Malware scanner"
  referenced_security_group_id = var.malware_scanner.security_group_id
  ip_protocol                  = "tcp"
  from_port                    = var.malware_scanner.port
  to_port                      = var.malware_scanner.port
}

resource "aws_vpc_security_group_egress_rule" "tasks_to_live_signals" {
  count = var.live_signals == null ? 0 : 1

  security_group_id            = aws_security_group.tasks.id
  description                  = "Broker of live signals"
  referenced_security_group_id = var.live_signals.security_group_id
  ip_protocol                  = "tcp"
  from_port                    = var.live_signals.port
  to_port                      = var.live_signals.port
}

resource "aws_vpc_security_group_ingress_rule" "endpoints_from_tasks" {
  security_group_id            = aws_security_group.endpoints.id
  description                  = "Tasks"
  referenced_security_group_id = aws_security_group.tasks.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_ingress_rule" "database_from_tasks" {
  security_group_id            = aws_security_group.database.id
  description                  = "Tasks"
  referenced_security_group_id = aws_security_group.tasks.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

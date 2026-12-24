resource "aws_db_subnet_group" "this" {
  name       = local.name
  subnet_ids = local.subnet_ids.database
}

resource "aws_db_parameter_group" "this" {
  name_prefix = "${local.name}-"
  family      = "postgres17"
  description = "Encrypted connections only, and no personal data in the logs"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  # Statements reach the server with their values filled in, so logging slow or failed ones would copy
  # personal data into the logs. pg_stat_statements shows slow statements without values.
  dynamic "parameter" {
    for_each = {
      "password_encryption"               = "scram-sha-256"
      "log_statement"                     = "ddl"
      "log_min_duration_statement"        = "-1"
      "log_min_error_statement"           = "panic"
      "log_error_verbosity"               = "terse"
      "log_parameter_max_length"          = "0"
      "log_parameter_max_length_on_error" = "0"
      "log_connections"                   = "1"
      "log_disconnections"                = "1"
      "idle_session_timeout"              = "3600000"
    }

    content {
      name  = parameter.key
      value = parameter.value
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_db_instance" "this" {
  #checkov:skip=CKV_AWS_353:It would copy statements, with the personal values in them, out of the database.
  identifier     = local.name
  engine         = "postgres"
  engine_version = "17"
  instance_class = var.database_instance_class
  db_name        = "benems"
  port           = 5432

  # The administrator's password is created and kept by the service, never in this state. The application
  # signs in with the roles from infra/database/roles.sql instead.
  username                      = "benems_admin"
  manage_master_user_password   = true
  master_user_secret_kms_key_id = aws_kms_key.this["operations"].arn

  storage_type          = "gp3"
  allocated_storage     = var.database_storage_gb
  max_allocated_storage = var.database_storage_gb * 5
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.this["database"].arn

  multi_az               = var.database_multi_az
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.database.id]
  publicly_accessible    = false
  ca_cert_identifier     = "rds-ca-rsa2048-g1"
  parameter_group_name   = aws_db_parameter_group.this.name

  iam_database_authentication_enabled = true

  backup_retention_period   = var.backup_retention_days
  backup_window             = "00:00-00:30"
  maintenance_window        = "sun:02:00-sun:03:00"
  copy_tags_to_snapshot     = true
  delete_automated_backups  = false
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name}-final"
  deletion_protection       = true

  auto_minor_version_upgrade      = true
  allow_major_version_upgrade     = false
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]
  monitoring_interval             = 60
  monitoring_role_arn             = aws_iam_role.service["database-monitoring"].arn

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [aws_cloudwatch_log_group.this]
}

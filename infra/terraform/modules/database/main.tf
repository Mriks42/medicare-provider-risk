# Module: database (M8): the serving database, RDS for PostgreSQL.
#
#   always on (free):
#   - DB subnet group in the private subnets (no route to the internet)
#   gated by var.enabled (make app-up / app-down):
#   - RDS PostgreSQL, smallest Graviton class, single-AZ, gp3, encrypted, not publicly accessible,
#     reachable only from the API, worker and pipeline security groups
#   - The master password is managed by RDS in Secrets Manager (manage_master_user_password): it
#     never appears in code, the plan or the state. It is used only by the one-off bootstrap that
#     creates the two application roles (mpr_app, mpr_loader); the services never use it.
#   - app-down deletes the instance after a final snapshot; app-up restores the newest snapshot
#     (var.snapshot_identifier, found by the Makefile), so users and job history survive. The
#     serving tables can always be reloaded from the S3 export without Snowflake.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

resource "aws_db_subnet_group" "this" {
  name        = "${var.name_prefix}-db"
  description = "Private subnets for the serving database"
  subnet_ids  = var.subnet_ids
}

resource "aws_db_parameter_group" "this" {
  name        = "${var.name_prefix}-pg${var.engine_version}"
  family      = "postgres${var.engine_version}"
  description = "Serving database: TLS required, slow-statement logging"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot" # how RDS stores it; a new instance starts with it in force
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "2000" # ms: log statements slower than 2 s
  }
}

resource "aws_db_instance" "this" {
  count = var.enabled ? 1 : 0

  identifier     = "${var.name_prefix}-db"
  engine         = "postgres"
  engine_version = var.engine_version
  instance_class = var.instance_class

  allocated_storage = var.allocated_storage
  storage_type      = "gp3"
  storage_encrypted = true

  db_name                     = var.snapshot_identifier == "" ? "mpr" : null
  username                    = var.snapshot_identifier == "" ? "mpr_admin" : null
  manage_master_user_password = true
  snapshot_identifier         = var.snapshot_identifier == "" ? null : var.snapshot_identifier

  db_subnet_group_name   = aws_db_subnet_group.this.name
  parameter_group_name   = aws_db_parameter_group.this.name
  vpc_security_group_ids = [var.security_group_id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period    = var.backup_retention_days
  delete_automated_backups   = true
  copy_tags_to_snapshot      = true
  auto_minor_version_upgrade = true
  apply_immediately          = true
  deletion_protection        = false # app-down must be able to delete it (after a snapshot)
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${var.name_prefix}-db-final-${formatdate("YYYYMMDDhhmm", timestamp())}"

  performance_insights_enabled = false
  monitoring_interval          = 0

  lifecycle {
    # the snapshot name is fixed when the instance is created; the restore source only matters then
    ignore_changes = [final_snapshot_identifier, snapshot_identifier, db_name, username]
  }
}

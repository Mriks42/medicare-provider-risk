# Module: database                                        (resources arrive in M8)
#
# Planned resources (hourly-billed parts are gated by var.enabled for app-down/app-up):
#   - DB subnet group (private subnets)                            always on, free
#   - RDS PostgreSQL (engine_version), instance_class, single-AZ,
#     allocated_storage GB gp3, backup retention backup_retention_days,
#     publicly_accessible = false, storage encrypted,
#     manage_master_user_password = true (RDS keeps the password in Secrets Manager),
#     final snapshot on destroy; app-up restores from the latest snapshot   gated
#   - Parameter group (pgvector needs no preload; CREATE EXTENSION vector in Alembic)

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

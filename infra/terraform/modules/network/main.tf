# Module: network (M5). Nothing here is billed by the hour.
#
#   - VPC (DNS hostnames on) and an internet gateway
#   - 2 public subnets in 2 AZs: Fargate tasks run here with a public IP. There is NO NAT
#     gateway; tasks reach the internet through the internet gateway.
#   - 2 private subnets with no route to the internet: RDS only (M8; an RDS subnet group needs
#     two AZs even for a single-AZ instance)
#   - S3 gateway endpoint on both route tables (free; lake traffic stays on the AWS network).
#     Its policy is the default full access on purpose: Snowflake's internal stage is an S3
#     bucket in another account, and the pipeline PUTs/GETs files there through this endpoint.
#   - The default security group is emptied, so nothing can use it by accident.
#   - Security group for the pipeline task: no inbound; outbound HTTPS, plus HTTP for OCSP
#     certificate checks (Snowflake connector).
#   - M8: security groups for the VPC Link, API and worker tasks, and RDS (see the end).

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_region" "current" {}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, var.az_count)
}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.name_prefix}-vpc" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-igw" }
}

resource "aws_subnet" "public" {
  count = var.az_count

  vpc_id                  = aws_vpc.this.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index)
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = false # tasks ask for a public IP explicitly

  tags = { Name = "${var.name_prefix}-public-${local.azs[count.index]}", Tier = "public" }
}

resource "aws_subnet" "private" {
  count = var.az_count

  vpc_id            = aws_vpc.this.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, 100 + count.index)
  availability_zone = local.azs[count.index]

  tags = { Name = "${var.name_prefix}-private-${local.azs[count.index]}", Tier = "private" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this.id
  }

  tags = { Name = "${var.name_prefix}-public" }
}

resource "aws_route_table_association" "public" {
  count = var.az_count

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-private" }
}

resource "aws_route_table_association" "private" {
  count = var.az_count

  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.public.id, aws_route_table.private.id]

  tags = { Name = "${var.name_prefix}-s3" }
}

# No rules at all: the default group stays unused.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-default-unused" }
}

resource "aws_security_group" "pipeline" {
  name        = "${var.name_prefix}-pipeline"
  description = "Pipeline Fargate task: no inbound; outbound HTTPS to the data sources, Snowflake and AWS APIs"
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-pipeline" }
}

resource "aws_vpc_security_group_egress_rule" "pipeline_https" {
  security_group_id = aws_security_group.pipeline.id
  description       = "HTTPS: data.cms.gov, oig.hhs.gov, NPI Registry, Snowflake, AWS APIs, S3"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

# The Snowflake connector checks certificate revocation (OCSP) over plain HTTP for Snowflake and
# for the S3 stage it uploads to (Snowflake lists port 80 to its OCSP cache and the CA responders
# as required). Without it every new connection waits for OCSP timeouts before failing open: the
# first AWS run spent minutes per connection. OCSP answers are signed, so HTTP is fine here.
resource "aws_vpc_security_group_egress_rule" "pipeline_http_ocsp" {
  security_group_id = aws_security_group.pipeline.id
  description       = "HTTP for OCSP certificate checks (Snowflake connector)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

# ---------------------------------------------------------------------------
# M8: the app. No inbound from the internet anywhere: the API accepts only the VPC Link, RDS only
# the API, worker and pipeline. Tasks reach AWS APIs, ECR, Snowflake and Claude over HTTPS.
# ---------------------------------------------------------------------------
resource "aws_security_group" "vpc_link" {
  name        = "${var.name_prefix}-vpc-link"
  description = "API Gateway VPC Link: outbound to the API tasks only"
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-vpc-link" }
}

resource "aws_security_group" "api" {
  name        = "${var.name_prefix}-api"
  description = "API tasks: inbound 8000 from the VPC Link only; outbound HTTPS and Postgres"
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-api" }
}

resource "aws_security_group" "worker" {
  name        = "${var.name_prefix}-worker"
  description = "Worker tasks: no inbound; outbound HTTPS (Claude, Snowflake, AWS), HTTP (OCSP), Postgres"
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-worker" }
}

resource "aws_security_group" "rds" {
  name        = "${var.name_prefix}-rds"
  description = "RDS Postgres: inbound 5432 from the API, worker and pipeline tasks only"
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name_prefix}-rds" }
}

resource "aws_vpc_security_group_egress_rule" "vpc_link_to_api" {
  security_group_id            = aws_security_group.vpc_link.id
  description                  = "To the API tasks"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = aws_security_group.api.id
}

resource "aws_vpc_security_group_ingress_rule" "api_from_vpc_link" {
  security_group_id            = aws_security_group.api.id
  description                  = "From the API Gateway VPC Link"
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
  referenced_security_group_id = aws_security_group.vpc_link.id
}

resource "aws_vpc_security_group_egress_rule" "https" {
  for_each = {
    api    = aws_security_group.api.id
    worker = aws_security_group.worker.id
  }
  security_group_id = each.value
  description       = "HTTPS: ECR, Secrets Manager, CloudWatch Logs, S3 (and Claude, Snowflake for the worker)"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

# Same reason as the pipeline: the Snowflake connector checks certificates over OCSP (HTTP).
resource "aws_vpc_security_group_egress_rule" "worker_http_ocsp" {
  security_group_id = aws_security_group.worker.id
  description       = "HTTP for OCSP certificate checks (Snowflake connector)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "to_rds" {
  for_each = {
    api      = aws_security_group.api.id
    worker   = aws_security_group.worker.id
    pipeline = aws_security_group.pipeline.id
  }
  security_group_id            = each.value
  description                  = "Postgres on RDS"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.rds.id
}

resource "aws_vpc_security_group_ingress_rule" "rds_from" {
  for_each = {
    api      = aws_security_group.api.id
    worker   = aws_security_group.worker.id
    pipeline = aws_security_group.pipeline.id
  }
  security_group_id            = aws_security_group.rds.id
  description                  = "Postgres from the ${each.key} tasks"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = each.value
}

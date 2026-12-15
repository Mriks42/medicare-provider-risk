# Module: network                                         (resources arrive in M5)
#
# Planned resources:
#   - VPC (DNS hostnames on), internet gateway
#   - 2 public subnets in 2 AZs: Fargate tasks run here with public IPs.
#     There is NO NAT gateway; tasks reach the internet through the IGW.
#   - 2 private subnets in 2 AZs with no route to the internet: RDS only
#     (the RDS subnet group needs two AZs even for a single-AZ instance)
#   - S3 gateway VPC endpoint on all route tables (free; keeps lake traffic private)
#   - Security groups:
#       pipeline task  : no inbound; outbound 443 (sources, Snowflake, AWS APIs), 5432 to RDS
#       api task       : inbound 8000 from the VPC Link SG only; outbound 5432 to RDS, 443
#       worker task    : no inbound; outbound 443 (Claude API, Snowflake), 5432 to RDS
#       vpc link       : outbound 8000 to the api task SG
#       rds            : inbound 5432 from the pipeline, api and worker SGs only

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

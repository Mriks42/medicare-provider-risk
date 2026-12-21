output "vpc_id" {
  description = "VPC ID."
  value       = aws_vpc.this.id
}

output "public_subnet_ids" {
  description = "Public subnets (Fargate tasks with public IPs; no NAT)."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Private subnets without internet access (RDS, M8)."
  value       = aws_subnet.private[*].id
}

output "pipeline_security_group_id" {
  description = "Security group of the pipeline task: no inbound, HTTPS out."
  value       = aws_security_group.pipeline.id
}

output "app_security_group_ids" {
  description = "Security groups of the app (M8): vpc_link, api, worker, rds."
  value = {
    vpc_link = aws_security_group.vpc_link.id
    api      = aws_security_group.api.id
    worker   = aws_security_group.worker.id
    rds      = aws_security_group.rds.id
  }
}

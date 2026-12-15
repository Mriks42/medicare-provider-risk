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

output "state_bucket" {
  description = "Name of the Terraform state bucket. `make tf-bootstrap` writes it into environments/<env>/backend.hcl."
  value       = aws_s3_bucket.state.bucket
}

output "region" {
  description = "Region of the state bucket."
  value       = var.region
}

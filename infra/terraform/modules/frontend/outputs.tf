output "url" {
  description = "The app's address (CloudFront)."
  value       = "https://${aws_cloudfront_distribution.this.domain_name}"
}

output "distribution_id" {
  description = "CloudFront distribution id (cache invalidation after a deploy)."
  value       = aws_cloudfront_distribution.this.id
}

output "web_bucket_name" {
  description = "Bucket for the web build (make web-deploy)."
  value       = aws_s3_bucket.web.bucket
}

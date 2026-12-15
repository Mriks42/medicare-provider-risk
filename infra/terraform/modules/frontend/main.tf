# Module: frontend                                        (resources arrive in M8)
#
# Planned resources:
#   - Private S3 web bucket for the React build (public access blocked)
#   - CloudFront distribution (default *.cloudfront.net certificate, no ACM needed):
#       default behavior   -> S3 web bucket through Origin Access Control
#       /api/* behavior    -> API Gateway HTTP API origin (caching disabled,
#                             all viewer headers except Host forwarded)
#       403/404 -> /index.html for client-side routing (no Lambda@Edge; it isn't
#                  available on the Free plan)
#   - Bucket policy allowing only this distribution (OAC)
#   CloudFront has no hourly charge and stays up during app-down. The web app shows
#   "the app is offline" when the API doesn't answer.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

#!/usr/bin/env bash
# Build the web app and publish it: hashed assets cached for a year, index.html never cached,
# then a CloudFront invalidation so the new index.html is served at once.
set -euo pipefail
cd "$(dirname "$0")/../.."
profile="${TF_AWS_PROFILE:-mpr}"
env_dir="infra/terraform/environments/${TF_ENV:-dev}"
out() { AWS_PROFILE="$profile" terraform -chdir="$env_dir" output -raw "$1"; }
bucket="$(out web_bucket_name)"
dist="$(out cloudfront_distribution_id)"

(cd apps/web && npm run build >/dev/null)
aws s3 sync apps/web/dist/assets "s3://$bucket/assets" --profile "$profile" --delete \
  --cache-control "public, max-age=31536000, immutable" --only-show-errors
aws s3 sync apps/web/dist "s3://$bucket" --profile "$profile" --delete --exclude "assets/*" \
  --cache-control "no-cache" --only-show-errors
aws cloudfront create-invalidation --profile "$profile" --distribution-id "$dist" --paths "/*" \
  --query 'Invalidation.Id' --output text >/dev/null
echo "web deployed to $(out app_url)"

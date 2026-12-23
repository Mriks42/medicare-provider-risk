#!/usr/bin/env bash
# make app-destroy, after the Terraform apply: delete the app database's final snapshots and the
# api and worker images in ECR (the repositories stay; the pipeline image is left alone).
set -euo pipefail
cd "$(dirname "$0")/../.."
profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
env="${TF_ENV:-dev}"

for snap in $(infra/scripts/latest-db-snapshot.sh --all); do
  aws rds delete-db-snapshot --profile "$profile" --region "$region" \
    --db-snapshot-identifier "$snap" --query 'DBSnapshot.DBSnapshotIdentifier' --output text
done

for repo in "mpr-$env/api" "mpr-$env/worker"; do
  ids="$(aws ecr list-images --profile "$profile" --region "$region" --repository-name "$repo" \
    --query 'imageIds' --output json)"
  if [ "$ids" = "[]" ]; then echo "$repo: no images"; continue; fi
  aws ecr batch-delete-image --profile "$profile" --region "$region" --repository-name "$repo" \
    --image-ids "$ids" --query 'length(imageIds)' --output text | sed "s|^|$repo: deleted |; s|$| image(s)|"
done

#!/usr/bin/env bash
# Print the newest final snapshot of the app database (taken by app-down), or nothing.
set -euo pipefail
profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
prefix="mpr-${TF_ENV:-dev}-db-final-"
aws rds describe-db-snapshots --profile "$profile" --region "$region" --snapshot-type manual \
  --query "reverse(sort_by(DBSnapshots[?starts_with(DBSnapshotIdentifier, '$prefix') && Status=='available'], &SnapshotCreateTime))[0].DBSnapshotIdentifier" \
  --output text | sed 's/^None$//'

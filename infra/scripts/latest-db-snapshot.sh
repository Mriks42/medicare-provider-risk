#!/usr/bin/env bash
# Print the newest final snapshot of the app database (taken by app-down), or nothing.
# --all: every final snapshot, one per line (make app-destroy deletes them).
set -euo pipefail
profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
prefix="mpr-${TF_ENV:-dev}-db-final-"
query="reverse(sort_by(DBSnapshots[?starts_with(DBSnapshotIdentifier, '$prefix') && Status=='available'], &SnapshotCreateTime))"
if [ "${1:-}" = "--all" ]; then
  aws rds describe-db-snapshots --profile "$profile" --region "$region" --snapshot-type manual \
    --query "$query[].DBSnapshotIdentifier" --output text | tr '\t' '\n' | sed '/^$/d'
else
  aws rds describe-db-snapshots --profile "$profile" --region "$region" --snapshot-type manual \
    --query "$query[0].DBSnapshotIdentifier" --output text | sed 's/^None$//'
fi

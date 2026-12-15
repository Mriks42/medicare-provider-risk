# Status and handoff

Last updated: 2026-12-15, at the end of M1. Read this first when you resume. It covers what exists, what was decided, and exactly what to do next.

## Milestones

| Milestone | State | Branch |
|---|---|---|
| M0: research, PLAN.md, setup.sql, Terraform skeleton | Done | `m0-research-plan` |
| M1: data foundation + dev-scope ingest | **Done; report delivered, waiting for the owner's go-ahead on M2** | `m1-data-foundation`, which contains M0 |
| M2: dbt clean layer, LEIE→NPI matching, exclusion filter | Next | create `m2-clean-and-matching` from `m1-data-foundation` |
| M3–M8 | Not started | |

Branches are local only. Nothing is pushed: the owner's rule is "don't push". Nothing has been merged to `main` yet either; ask the owner before merging.

## What exists right now

**AWS** (account in "projects" mode, region `us-east-2`, Free plan; the console showed $120 of credits on 2026-12-14 and a plan end of 2027-06-15):
- Terraform state bucket `mpr-tfstate-<account>-us-east-2`, created by `infra/terraform/bootstrap`. Its local state file is git-ignored and sits in `infra/terraform/bootstrap/`.
- The env `infra/terraform/environments/dev` has 21 resources, with remote state in that bucket:
  - lake bucket `mpr-dev-lake-<account>`
  - ECR repositories `mpr-dev/{pipeline,api,worker}`, all empty
  - IAM role `mpr-dev-snowflake-s3`, trust set from the handshake but unusable (see Deviations)
  - IAM role `mpr-dev-pipeline-local` and policy `mpr-dev-pipeline-lake`
  - Secrets `mpr-dev/snowflake/pipeline-private-key` and `mpr-dev/snowflake/agent-private-key`, values set with the CLI
  - budget `mpr-dev-monthly` at $25
- Nothing hourly-billed exists. The estimated running cost is about $1/month.

**Snowflake** (Enterprise trial with $400 of credits, ending about 2027-01-28; region AWS_US_EAST_2):
- **setup.sql Part A has been run**:
  - warehouses `MPR_PIPELINE_WH` and `MPR_AGENT_WH`
  - monitor `MPR_MONTHLY_RM`, 40 credits/month
  - database `MPR` with schemas RAW, CLEAN, FEATURES, ML, SERVING, AGENT and OPS
  - roles `PIPELINE_ROLE`, `APP_EXPORT` and `AGENT_READER`
  - service users `MPR_PIPELINE_SVC` and `MPR_AGENT_SVC`, key-pair auth, verified
- Part B has been run: the storage integration `MPR_S3_INT` and the stages `RAW.S3_RAW_STAGE` and `SERVING.S3_SERVING_STAGE`. These exist but can't reach S3.
- The pipeline created stage `RAW.LANDING_STAGE` (internal; the real load path) and file format `RAW.PARQUET_FF`.
- Data loaded so far:

  | Table | Contents | Rows |
  |---|---|---|
  | `RAW.CMS_BY_PROVIDER` | 2021 (release 2025-03-26) | 1,198,754 |
  | | 2022 (2025-03-26) | 1,230,293 |
  | | 2023 (2025-09-09) | 1,259,343 |
  | `RAW.LEIE_SNAPSHOTS` | release 2026-12-10, label 11-2026, covers through 2026-11-30 | 84,316 |
  | `RAW.LEIE_SUPPLEMENTS` | 23 months, 2025-01 to 2026-11 | 6,165 |
  | `OPS.INGEST_MANIFEST` | one row per file | 51 rows |

  The CMS counts match the counts CMS publishes for each file. `CMS_BY_PROVIDER` has 87 columns: 81 source columns as VARCHAR, plus DATA_YEAR, _RELEASE, _SOURCE_URL, _FILE, _LOADED_AT and _RUN_ID. 2013–2016 files have only 56 source columns.
- Credits used through M1: about 0.45.

**Local machine** (macOS, zsh):
- Installed: uv, Python 3.12 (pinned by uv; the system Python is 3.14), Docker, Terraform 1.17.3, AWS CLI 2.44.
- `.env` is filled in (git-ignored):
  - `STORAGE_BACKEND=s3`
  - `AWS_PROFILE=mpr-pipeline`
  - `LAKE_BUCKET`
  - `SNOWFLAKE_ACCOUNT`
  - `JWT_SECRET`
- `keys/` holds the two Snowflake private keys, plus filled copies of the setup SQL. It's git-ignored.
- `~/.aws/config` profiles:
  - `mpr` is the owner's `aws login` session. It is used for Terraform.
  - `mpr-pipeline` assumes `mpr-dev-pipeline-local`. It is used by the pipeline, which can't delete under `raw/`.
- `infra/terraform/environments/dev/terraform.tfvars` and `backend.hcl` are filled in and git-ignored.

## How to resume

```bash
aws login --profile mpr            # if a command says credentials expired (they last 12 h, renew for 90 days)
make setup                         # uv sync
make test && make lint             # 30 tests, ruff + mypy clean at end of M1
make tf-outputs                    # bucket, roles, ECR URLs
make ingest-dev                    # idempotent: re-running loads nothing new
make dagster-dev                   # UI at http://localhost:3000
```

Terraform commands go through the Makefile, which sets `AWS_PROFILE=mpr` for Terraform only. Pipeline commands take `AWS_PROFILE=mpr-pipeline` from `.env`.

## Deviations from the brief (all approved by the owner)

1. **App Runner → ECS Fargate + API Gateway HTTP API (VPC Link + Cloud Map).** App Runner is closed to new AWS customers.
2. **Snowflake loads through an internal stage, not the S3 external stage.** The account is an AWS "projects" account, and its unmodifiable managed RCP `DenyAnyoneOutsideMyOrgAndAWS` denies `sts:*` and `s3:*` to principals outside the AWS organization, Snowflake's IAM user included. `SYSTEM$VALIDATE_STORAGE_INTEGRATION` fails with "not authorized to perform sts:AssumeRole".
   - The pipeline reads each Parquet file from S3, PUTs it from memory into `RAW.LANDING_STAGE`, runs COPY INTO, then REMOVEs the staged copy. S3 remains the permanent archive.
   - Serving exports (M5) must be written to S3 by the pipeline. Snowflake can't unload to S3.
   - The owner chose this over upgrading. Turning on advanced features (Paid plan first, irreversible, no spend limits) would allow the external stage, and the code already supports `EXTERNAL_RAW_STAGE`.
3. **GitHub Actions OIDC deploys are blocked** by the managed SCP `DenyIAMRestrictedActions` (`iam:*Provider*`). CI without AWS still works. This is decided at M8: laptop deploy with `aws login`, or advanced features. The owner was advised **not** to create a new AWS account: they aren't eligible for new-customer credits again, and AWS confirmed that on its sign-up page.
4. Two Snowflake service users and two warehouses (pipeline and agent), plus schemas AGENT and OPS.
5. A uv workspace (`libs/common`, `pipeline`) with a single `uv.lock`. Python 3.12.
6. Terraform module `ci` (GitHub OIDC). It's blocked for now (see 3).

## Next: M2 (dbt clean layer, LEIE→NPI matching, exclusion-type filter)

1. Branch `m2-clean-and-matching` from `m1-data-foundation`.
2. Add a `dbt/` project with dbt-snowflake and dbt-duckdb profiles (duckdb for CI on fixtures in `dbt/seeds`), and with schema names fixed to CLEAN, FEATURES and so on (override `generate_schema_name`). Keep SQL portable, with Snowflake-only syntax in macros.
   - Staging models over `RAW.CMS_BY_PROVIDER`, `RAW.LEIE_SNAPSHOTS` and `RAW.LEIE_SUPPLEMENTS`. Dedupe by latest `_RELEASE` per natural key.
   - Clean models:
     - `clean.provider_year`: typed, one row per (npi, year); standardized NPI (10 digits) and specialty
     - `clean.leie_exclusions`: typed dates; `npi` = null when 0000000000
     - `clean.leie_reinstatements`
   - Tests:
     - npi not null
     - unique (npi, year)
     - accepted values (entity code I/O, state codes, the EXCLTYPE list)
     - row counts per year within expected ranges
3. LEIE → NPI matching (Dagster asset `npi_matching`). Use the NPI when present. Otherwise query the NPI Registry API (`https://npiregistry.cms.hhs.gov/api/?version=2.1`) by last_name + first_name + state, enumeration_type NPI-1.
   - Facts found in M0:
     - `limit` is capped at 200
     - a state-only search is rejected
     - wildcards need at least 2 characters
     - a `last_name` search also returns people whose other or former names match, so re-check names locally
     - no rate-limit headers; use about 2 QPS with backoff and jitter
   - Score each candidate on name (incl. middle initial), state and city, specialty/taxonomy versus LEIE SPECIALTY/GENERAL, and uniqueness. Confidence is high, medium or low, and only high feeds labels.
   - Cache every API response, in S3 under `raw/npi_registry_cache/` and in a Snowflake table, so reruns are free. Report match rates.
4. Exclusion-type filter. Proposed in PLAN.md §5:
   - **Fraud-related:** 1128a1, a3, b1, b2, b6, b7, b16, 1128Aa, BRCH CIA, BRCH SA
   - **Everything else** is not fraud-related.

   Put it in a dbt seed (`exclusion_types.csv`) with a column saying fraud-related or not, plus the rationale.
5. Stop and report:
   - match rates
   - 10 sample matches, including uncertain ones
   - the exclusion-type table for the owner to confirm
6. Keep it small: commits per step, tests for the matching logic (fixtures with fake API responses), credits used.

Later milestones follow [BRIEF.md](BRIEF.md) and [PLAN.md](PLAN.md). Key dates:
- **The Snowflake trial ends about 2027-01-28.** M1–M5 Snowflake-heavy work should be done before then. After that, the owner decides between pay-as-you-go and the duckdb fallback.
- **The AWS Free plan ends 2027-06-15.**

## Working with the owner

- Stop at every milestone checkpoint and wait for an explicit go-ahead. Use one branch per milestone and small commits. Never push.
- Before any `terraform apply` that creates hourly-billed resources, show the plan and the monthly cost, and wait for OK. Mention the cost even for cheap applies. The owner is cost-conscious.
- The owner runs ACCOUNTADMIN SQL in Snowsight. Give exact click paths for the screen they show. Copying SQL to their clipboard with `pbcopy` works well. In Snowsight, Cmd+Enter runs one statement; Run All is under the ▾ next to ▶.
- Explain in plain language. The owner asks follow-ups to understand, and wants interview-ready explanations.
- The shell is zsh. Bash tool commands with heredocs or complex quoting sometimes trip a safety check. Use the Write and Edit tools for file edits instead.

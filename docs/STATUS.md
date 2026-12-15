# Status and handoff

Last updated: 2026-12-15, at the M2 checkpoint. Read this first when you resume. It covers what exists, what was decided, and exactly what to do next.

## Milestones

| Milestone | State | Branch |
|---|---|---|
| M0: research, PLAN.md, setup.sql, Terraform skeleton | Done | `m0-research-plan` |
| M1: data foundation + dev-scope ingest | Done | `m1-data-foundation`, which contains M0 |
| M2: dbt clean layer, LEIE→NPI matching, exclusion filter | **Done; report delivered, waiting for the owner's go-ahead and two decisions (see "M2 results")** | `m2-clean-and-matching`, which contains M1 |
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
- Built in M2 (dbt project in `dbt/`, schema CLEAN):

  | Object | Rows | What |
  |---|---:|---|
  | `CLEAN.PROVIDER_YEAR` | 3,688,390 | one row per (npi, data_year), typed, standardized specialty and state, RUCA class |
  | `CLEAN.LEIE_EXCLUSIONS` | 85,519 | every exclusion ever seen (84,251 current, 1,252 reinstated from supplements, 16 no longer listed) |
  | `CLEAN.LEIE_REINSTATEMENTS` | 1,252 | from the monthly reinstatement supplements |
  | `CLEAN.LEIE_EXCLUSION_NPI` | 85,519 | attributed NPI, source (leie / registry), confidence, `label_eligible` |
  | `CLEAN.LEIE_NPI_MATCH_RESULTS` | 4,904 | written by the `npi_matching` asset (Python) |
  | `OPS.NPI_MATCH_VALIDATION` | 500 | validation + impostor test results |
  | `RAW.NPI_REGISTRY_CACHE` | ~10,100 | every NPI Registry answer; also in S3 `raw/npi_registry_cache/` |
  | seeds `EXCLUSION_TYPES`, `STATE_CODES`, `SPECIALTY_MAP` | | reference tables |
  | views `STG_*` | | staging |
- Credits used: about 0.45 through M1, about 1.3 in M2 (most of it from flushing the API cache every 200 answers during the 90-minute matching run; now every 2,500).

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
make test && make lint             # pytest, ruff, mypy
make tf-outputs                    # bucket, roles, ECR URLs
make ingest-dev                    # idempotent: re-running loads nothing new
make dbt-ci                        # dbt build on synthetic fixtures with dbt-duckdb (no Snowflake)
make dbt-build                     # dbt build on Snowflake (ARGS="--select provider_year")
make clean-dev                     # dbt -> npi_matching -> dbt; ~5 min when the API cache is warm
make dagster-dev                   # UI at http://localhost:3000
```

79 Python tests and 63 dbt CI checks pass at the M2 checkpoint; ruff and mypy are clean.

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
7. **Final decision (2026-12-15): the owner will not upgrade to the Paid plan or advanced features, now or later.** Consequences:
   - The internal-stage load path is permanent.
   - M8: GitHub Actions does CI only. For deploys, first try AWS services that pull from GitHub (Amplify Hosting for the web app, CodePipeline + CodeBuild with a GitHub connection for API/worker). It's unverified whether the Free plan offers them and the account's policies allow them. Fallback: `make deploy` from the laptop.
   - The AWS account closes when the Free plan ends (2027-06-15) or the credits run out. The M8 app must be up only for demos (`make app-down` otherwise). **Before 2027-06-15:** copy `raw/` from the lake to local disk and record screenshots or a demo video for the README.
8. `leie_raw_tables` (M1) is now a multi-asset with one asset per RAW table (`leie_snapshots_raw_table`, `leie_supplements_raw_table`), because dagster-dbt maps each dbt source to its own asset.
9. NPI matching covers fraud-related individuals excluded on or after 2022-01-01 (the dev label windows). M4 extends `excluded_since` to 2014-01-01: about 8,300 more API calls, about 70 minutes, once. Entities (NPI-2) are not matched.

## M2 results (checkpoint, 2026-12-15)

**Clean layer.**
- 54 dbt tests pass on Snowflake, 63 checks pass on the dbt-duckdb fixtures.
- `provider_year` equals RAW exactly: 1,198,754 / 1,230,293 / 1,259,343 rows for 2021–2023, unique per (npi, year).
- LEIE history recovered 1,252 reinstated exclusions (522 fraud-related) that the current file no longer lists.

**NPI matching** (fraud-related individuals excluded since 2022-01-01 with no LEIE NPI: 4,904):
- 9,110 API calls, 86 minutes, all cached (S3 + Snowflake). Reruns make 0 calls.
- Results: high 53 (1.1%), medium 144 (2.9%), low 1,686 (34.4%), none 3,021 (61.6%).
- Most of these people (aides, employees, business owners, recruiters) never had an NPI and don't bill Medicare Part B.

**Validation (500 LEIE individuals whose NPI is known):**

| Confidence | Person in the registry: matches | correct | Person hidden (impostor test): wrong matches |
|---|---:|---:|---:|
| high | 268 | 268 (100%) | 2 (0.4%) |
| medium | 65 | 64 (98.5%) | 10 (2.0%) |
| low | 112 | 81 (72%) | 153 (30.6%) |
| none | 55 | | 335 |

What the two tests mean together:
- Only about 1–2% of the 4,904 are actually in the registry. So even a 0.4% false-high rate makes roughly a third of the 53 "high" matches wrong people (wide uncertainty: 2 impostor events).
- Most "medium" matches are wrong.
- The billing check agrees:
  - Of 18 checkable "medium" matches in billing, 11 kept billing after their exclusion year, which is impossible for a correctly excluded provider. For LEIE's own NPIs it's 0 of 76.
  - Of the 4 "high" matches in billing, 1 is strong (a cardiologist who stops billing before exclusion), 2 are plausible, and 1 is doubtful.

**Impact on labels.** Fraud-related individuals excluded 2022+ whose NPI appears in 2021–2023 billing:

| NPI source | Count |
|---|---:|
| LEIE gives the NPI | 281 |
| high match | 4 |
| medium match | 32 (11 contradicted by billing) |
| low match | 277 (51 contradicted) |

Labels are therefore driven by LEIE's own NPIs. Matching changes very little, and mostly adds risk.

**Open decisions for the owner (asked at the checkpoint):**
1. **Labels from registry matches.**
   - Recommended: labels use LEIE NPIs only. Provider-years whose NPI has any registry match to a fraud-related exclusion in the window are dropped from training and evaluation (neither 1 nor 0) but still scored.
   - Alternative: LEIE + high as planned, with a veto when the NPI bills after the exclusion year.
2. **Exclusion-type split** in `dbt/seeds/exclusion_types.csv`: confirm as proposed (PLAN.md section 5).

## Next: M3 (features and labels)

1. Branch `m3-features-labels` from `m2-clean-and-matching`.
2. Labels in dbt (`FEATURES` or a `LABELS` model), following PLAN.md section 6 and the decisions above.
   - label = 1 if a fraud-related exclusion with EXCLDATE in [Jan 1 t+1, Dec 31 t+2]
   - drop provider-years at or after any exclusion
   - drop years whose window isn't fully observed
   - drop uncertain-match provider-years
   - decide whether windows holding only a non-fraud exclusion are dropped
3. Features per provider-year from `provider_year`, using only year t and earlier: volumes, payments, per-beneficiary ratios, service mix, year-over-year changes, and peer z-scores/percentiles within specialty + state and nationally. Each feature has a plain-English sentence template.
4. No-leakage tests, e.g. features for year t unchanged when later years are removed.
5. Report positives per year, base rate, no-leakage test results, and 5 example provider-years with plain-English features. STOP.

## Working with the owner

- Stop at every milestone checkpoint and wait for an explicit go-ahead. Use one branch per milestone and small commits. Never push.
- Before any `terraform apply` that creates hourly-billed resources, show the plan and the monthly cost, and wait for OK. Mention the cost even for cheap applies. The owner is cost-conscious.
- The owner runs ACCOUNTADMIN SQL in Snowsight. Give exact click paths for the screen they show. Copying SQL to their clipboard with `pbcopy` works well. In Snowsight, Cmd+Enter runs one statement; Run All is under the ▾ next to ▶.
- Explain in plain language. The owner asks follow-ups to understand, and wants interview-ready explanations.
- The shell is zsh. Bash tool commands with heredocs or complex quoting sometimes trip a safety check. Use the Write and Edit tools for file edits instead.

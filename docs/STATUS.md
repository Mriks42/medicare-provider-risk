# Status and handoff

Last updated: 2026-12-15, at the M4 checkpoint. Read this first when you resume. It covers what exists, what was decided, and exactly what to do next.

## Milestones

| Milestone | State | Branch |
|---|---|---|
| M0: research, PLAN.md, setup.sql, Terraform skeleton | Done | `m0-research-plan` |
| M1: data foundation + dev-scope ingest | Done | `m1-data-foundation`, which contains M0 |
| M2: dbt clean layer, LEIE→NPI matching, exclusion filter | Done; both decisions taken (see "M2 results") | `m2-clean-and-matching`, which contains M1 |
| M3: features and labels | Done; decisions taken (see "M3 results") | `m3-features-labels`, which contains M2 |
| M4: all years, models, evaluation | **Done; report delivered, waiting for the owner's go-ahead (see "M4 results")** | `m4-models`, which contains M3 |
| M5–M8 | Not started | |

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
- M4: RAW holds all 12 CMS years (13,528,933 rows); `ML.TRAINING_SET` holds the last training sample; MLflow tracking in `mlruns/mlflow.db` (local) with artifacts in `s3://<lake>/mlflow/`; model `mpr-fraud-risk@champion` (version 2).
- Built in M3 (schema FEATURES): `PROVIDER_YEAR_LABELS` and `PROVIDER_YEAR_FEATURES` (3,688,390 rows each), seed `CLEAN.FEATURE_CATALOG` (89 features).
- Credits used: about 0.45 through M1, about 1.3 in M2 (most of it from flushing the API cache every 200 answers during the 90-minute matching run; now every 2,500), about 0.2 in M3, about 0.3 in M4. Total about 3.2 of the trial.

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
make features-dev                  # features + labels + no-leakage tests (~2 min)
make feature-examples              # 5 example provider-years in plain English
make train-all                     # final model (~9 min); make train-all-3y for the sensitivity check
make dagster-dev                   # UI at http://localhost:3000
```

193 Python tests and 87 dbt CI checks pass at the M4 checkpoint; ruff and mypy are clean.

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

**Decisions (taken by the owner on 2026-12-15, before M3):**
1. **Labels from registry matches.**
   - Recommended: labels use LEIE NPIs only. Provider-years whose NPI has any registry match to a fraud-related exclusion in the window are dropped from training and evaluation (neither 1 nor 0) but still scored.
   - Alternative: LEIE + high as planned, with a veto when the NPI bills after the exclusion year.
2. **Exclusion-type split** in `dbt/seeds/exclusion_types.csv`: confirm as proposed (PLAN.md section 5).

## M3 results (checkpoint, 2026-12-15)

**Decisions applied from the M2 checkpoint:**
- Labels use only NPIs that LEIE gives itself. Registry matches of any confidence make a 0 "uncertain".
- The exclusion-type split is confirmed.

**Labels** (`FEATURES.PROVIDER_YEAR_LABELS`, PLAN.md section 6):
- LEIE "11-2026" covers through 2026-11-30, so the windows of 2021–2023 are complete. 2024 becomes labelable with the "01-2027" file, around February 2027.

| Year | Provider-years | In training/eval | Positives | Base rate | Dropped: prior exclusion / uncertain match / non-fraud only |
|---|---:|---:|---:|---:|---|
| 2021 | 1,198,754 | 1,198,563 | 76 | 0.0063% | 7 / 108 / 76 |
| 2022 | 1,230,293 | 1,230,085 | 86 | 0.0070% | 12 / 110 / 87 |
| 2023 | 1,259,343 | 1,259,128 | 62 | 0.0049% | 10 / 112 / 93 |
| Total | 3,688,390 | 3,687,776 | 224 (165 distinct NPIs) | 0.0061% | 29 / 330 / 256 |

- Positives by type: mostly 1128a1 (160), then 1128a3 (26), 1128b7 (24), 1128b1 (9), 1128b6 (3), BRCH SA (2).
- By specialty group: physicians 156, practitioners 59, suppliers 9. The top specialties are Internal Medicine 48 and Family Practice 39.
- **The base rate is about 1 in 16,000, 3–8 times lower than PLAN.md's estimate.** Most LEIE-NPI fraud exclusions belong to people absent from Part B rendering billing in the two years before (e.g. 2022: 26 of 327 appear in 2021–2023 billing). Many excluded physicians stopped billing well before the exclusion date.
- A 3-year window would give 158 instead of 76 positives for 2021, and 127 instead of 86 for 2022. The brief fixes 2 years; this is recorded for the M4 discussion, not changed.

**Features** (`FEATURES.PROVIDER_YEAR_FEATURES`, 3,688,390 rows, 89 feature columns; built in about 70 s on XS):
- context
- volume and payments
- intensity (per beneficiary, per service, per code, charge-to-allowed)
- mix (drug share, age, dual eligibility, risk score, 25 chronic-condition shares)
- year-over-year change from t-1
- peer z-scores (log scale) and percentiles within specialty × state and specialty nationally

Each feature column has a sentence in `dbt/seeds/feature_catalog.csv`, rendered by `mpr_ml.feature_text` (`make feature-examples`).

**No-leakage tests:**
- `tests/assert_features_use_only_past.sql` rebuilds the features for every year except the latest with all later years removed, and requires identical values. It passes on Snowflake (2021 and 2022 rebuilt; 52 s) and on the CI fixtures.
- It was checked to fail: an injected "next year's payment" column made it fail on 15 rows, and the catalog test caught the column too.
- Label invariants are tested: a positive's exclusion falls after year t and inside its window; label NULL ⇔ window incomplete; training rows have no prior exclusion; an uncertain match never coexists with label 1.

**Tests:** 183 Python tests and 86 dbt CI checks pass; ruff and mypy are clean.

**Data quirk for M4:** anesthesia "services" are time units, so services-per-beneficiary z-scores are extreme for Anesthesiology and CRNAs (up to +30). The model will cope, but explanations should prefer the payment-based measures for those specialties.

**Open for the owner:**
1. ~~Confirm that windows holding only a non-fraud exclusion are dropped from training and evaluation (256 provider-years).~~ Confirmed by the owner on 2026-12-15.
2. ~~The low base rate: keep the 2-year window?~~ Owner: keep 2 years, report 3 years as a sensitivity check (done in M4).

## M4 results (checkpoint, 2026-12-15)

**Data, all 12 CMS years:**
- 2013–2024: 13,528,933 provider-years, each year equal to the CMS published count. Loaded through the internal stage in about 13 minutes.
- `specialty_map` gained 37 older and 2024 spellings.
- Full dbt build: 87 tests pass in 8.4 minutes. The features take 5.3 minutes on XS, and the leakage test at 2014, 2018 and 2022 takes 133 s.

**NPI matching back to 2014:**
- 13,490 exclusions in scope. Results: high 207, medium 405, low 4,781, none 8,097.
- About 15,900 new API calls, all cached, with 0 errors.
- Impostor test on a fresh 500-person sample: 2 wrong "high" and 9 wrong "medium", the same as in M2.
- About 100 uncertain provider-years per year (1,276 in total) are left out of training and evaluation.

**Labels (2-year window):** positives per year:

| 2013 | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 76 | 78 | 95 | 77 | 91 | 74 | 57 | 68 | 76 | 86 | 62 |

840 in total. 2024 isn't labelable yet.

**Models.** Train 2014–2021 (616 positives, negatives sampled at 10% and weighted), validate 2022, test 2023 (full year, 62 positives). Details are in `docs/results/all_2y.md` and `docs/MODEL_CARD.md`.

| Model | Test PR-AUC (95% CI) | Top 1%: hits of 62 | Lift at 1% |
|---|---|---:|---:|
| Peer-outlier rule (baseline) | 0.0001 (0.0001–0.0004) | 2 | 3.2× |
| Logistic regression | 0.0002 (0.0001–0.0007) | 2 | 3.2× |
| **LightGBM (main)** | **0.0010 (0.0004–0.0041)** | **14** | **22.6×** |
| Isolation Forest | 0.0001 (0.0001–0.0003) | 3 | 4.8× |

- **The registered model:** LightGBM is `mpr-fraud-risk` version 2, alias **`champion`**, MLflow run `6dcc622e…`, with its artifacts in `s3://<lake>/mlflow/mpr-all-2y/`. Version 1 is the dev model, tagged `dev-only`.
- **The strongest signal is a sudden billing collapse** (payment down 70–95% from the year before). Many excluded providers stop billing before the exclusion (arrest, investigation, payment suspension), so the model partly finds providers already in trouble.
- **Specialty and state are strong inputs.**
- **Fairness:** top-1% flag rates are 0.5–1.5% across large states, and physicians are flagged at 1.25% vs practitioners 0.72%. Per-group precision rests on 0–8 positives, so it is not statistically distinguishable.
- **The 3-year window sensitivity check** (train 2014–2020, test 2022): LightGBM's top 1% holds 42 of 127 (33×), PR-AUC 0.0044 (0.0021–0.0145). That is clearly stronger and steadier. The production model keeps the brief's 2-year label; switching is an owner decision.
- **Dev scope** (train 2021 only) was weak, with lift of 11× at best (`docs/results/dev_2y.md`). Training on 8 years is what made LightGBM useful.

**Cost and timing:**
- Final training took 8.5 minutes (2-year) and 7.7 minutes (3-year) on the laptop, peak memory 6.6 GB.
- Snowflake: about 0.3 credits in M4, about 3.2 in total.
- AWS: the S3 lake grew by about 1.3 GB of Parquet plus the NPI cache and MLflow artifacts, a few cents a month. No hourly resources.

**Decisions taken during M4 (owner):**
- Keep the 2-year label window and report 3-year as a sensitivity check.
- Never upgrade the AWS account (see Deviations 7).
- The "by Provider and Service" dataset is deferred to an optional M5b, loaded through Fargate before the Snowflake trial ends.

**Open for the owner:**
- The go-ahead for M5. The owner said to start it later.
- Whether to push to GitHub, and how. Nothing is pushed; `m4-models` holds all the work.

## Next: M5 (scoring, monitoring, live check, export, schedules, one AWS run)

1. Branch `m5-production` from `m4-models`.
2. **Batch scoring** with `mpr-fraud-risk@champion` of **2022, 2023 and 2024** (owner, 2026-12-15).
   - 2024 is the official risk list.
   - 2022–2023 are out-of-sample, for each provider's risk history and the live check.
   - 2013–2021 are not scored: the model trained on them. An honest history there needs a walk-forward backtest, which is an optional later add-on.
   - Write to `ML.SCORES`: npi, year, score, tier, percentile, top 3 reasons (SHAP sentences), model_version, scored_at.
   - Tiers by rank, e.g. top 1% = high.
3. **Monitoring:**
   - data freshness per source, dbt test results, feature drift (year over year), credits per run
   - the **live check:** for providers newly excluded in each new LEIE file, the percentile the model ranked them at before. Keep the history.
4. **Export** serving tables to Postgres (local Docker for now), and the S3 Parquet fallback for after the trial.
5. **Dagster schedule:** monthly after the 10th (LEIE update), plus a monthly check for a new CMS year.
6. **Container + Terraform:**
   - Package the pipeline as an image (ECR); EventBridge triggers a Fargate task in a public subnet, with no NAT. Size the task at about 8 GB for scoring.
   - MLflow tracking needs a home reachable from Fargate (SQLite file synced via S3, or Postgres).
   - Show the plan and monthly cost before applying.
7. Run it once in AWS end to end. Then STOP with the logs, duration and cost.
8. Optional M5b afterwards: the "by Provider and Service" dataset (service-mix features), loaded through Fargate.

## Working with the owner

- Stop at every milestone checkpoint and wait for an explicit go-ahead. Use one branch per milestone and small commits. Never push.
- Before any `terraform apply` that creates hourly-billed resources, show the plan and the monthly cost, and wait for OK. Mention the cost even for cheap applies. The owner is cost-conscious.
- The owner runs ACCOUNTADMIN SQL in Snowsight. Give exact click paths for the screen they show. Copying SQL to their clipboard with `pbcopy` works well. In Snowsight, Cmd+Enter runs one statement; Run All is under the ▾ next to ▶.
- Explain in plain language. The owner asks follow-ups to understand, and wants interview-ready explanations.
- The shell is zsh. Bash tool commands with heredocs or complex quoting sometimes trip a safety check. Use the Write and Edit tools for file edits instead.

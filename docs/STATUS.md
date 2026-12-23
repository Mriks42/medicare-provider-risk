# Status and handoff

Last updated: 2026-12-22. All milestones M0–M8 are done and approved; the app is live at https://d1ug7fvpl0qoiy.cloudfront.net (demo mode) until about 2026-12-26. Read this first when you resume. It covers what exists, what was decided, and exactly what to do next.

## Milestones

| Milestone | State | Branch |
|---|---|---|
| M0: research, PLAN.md, setup.sql, Terraform skeleton | Done | `m0-research-plan` |
| M1: data foundation + dev-scope ingest | Done | `m1-data-foundation`, which contains M0 |
| M2: dbt clean layer, LEIE→NPI matching, exclusion filter | Done; both decisions taken (see "M2 results") | `m2-clean-and-matching`, which contains M1 |
| M3: features and labels | Done; decisions taken (see "M3 results") | `m3-features-labels`, which contains M2 |
| M4: all years, models, evaluation | Done; owner said go for M5 | `m4-models`, which contains M3 |
| M5: scoring, monitoring, export, schedule, Fargate | Done; deployed to AWS and run once (see "M5 AWS run"). Owner approved deviations 10–13 and said go for M6 (2026-12-16) | `m5-production`, which contains M4 |
| M6: API, worker, job queue, investigator app (local, Docker Compose) | Done. Owner approved deviations 14–17 and said go for M7 (2026-12-19) | `m6-app`, which contains M5 |
| M7: AI features (RAG, Ask the data, briefs) + evaluation | Done; owner said go for M8 (2026-12-21) | `m7-ai`, which contains M6 |
| M8: deploy to AWS, CI, README / RUNBOOK / COSTS / ROADMAP | **Done; approved by the owner with deviations 18–30 (2026-12-22). App live until about 2026-12-26** | `m8-deploy`, which contains M7 |

On 2026-12-22 the owner had `main` published: it was fast-forwarded to `m8-deploy` and pushed to the public GitHub repository, after AWS account numbers and personal sign-in notes were removed from every commit (so commit ids changed; ECR image tags from before are still valid but no longer match a commit). The milestone branches stay local. Push only when the owner asks, and never rewrite `main`'s history again.

## What exists right now

**AWS** (account in "projects" mode, region `us-east-2`, Free plan; the console showed $120 of credits on 2026-12-14 and a plan end of 2027-06-15):
- Terraform state bucket `mpr-tfstate-<account>-us-east-2`, created by `infra/terraform/bootstrap`. Its local state file is git-ignored and sits in `infra/terraform/bootstrap/`.
- The env `infra/terraform/environments/dev` had 21 resources after M1 (54 after M5), with remote state in that bucket:
  - lake bucket `mpr-dev-lake-<account>`
  - ECR repositories `mpr-dev/{pipeline,api,worker}` (api and worker still empty)
  - IAM role `mpr-dev-snowflake-s3`, trust set from the handshake but unusable (see Deviations)
  - IAM role `mpr-dev-pipeline-local` and policy `mpr-dev-pipeline-lake`
  - Secrets `mpr-dev/snowflake/pipeline-private-key` and `mpr-dev/snowflake/agent-private-key`, values set with the CLI
  - budget `mpr-dev-monthly` at $25
- Hourly-billed resources exist only while the app is up (M8, below). Without the app the account costs about $1/month.
- **M5, applied 2026-12-16 with the owner's OK (33 resources, then the OCSP rule; 55 in the env now):**
  - VPC `10.40.0.0/16` with 2 public and 2 private subnets, internet gateway (no NAT), S3 gateway endpoint, pipeline security group (HTTPS out, plus HTTP out for OCSP: one more rule, added after the first run started, 34 resources in total)
  - ECS cluster `mpr-dev`, task definition `mpr-dev-pipeline` (ARM64, 2 vCPU / 12 GB, image `mpr-dev/pipeline:8291740e7177`), log group `/ecs/mpr-dev/pipeline`
  - EventBridge rule `mpr-dev-pipeline-monthly`: `cron(0 9 12 * ? *)`, **enabled**. The first scheduled run is 2027-01-12 09:00 UTC.
  - SNS topic `mpr-dev-alerts` with an email subscription that the owner must confirm once; the task-failure rule; the schedule-failure alarm
  - ECR `mpr-dev/pipeline`: image `8291740e7177`, 440 MB compressed (pushed with a build attestation, so 3 ECR entries; later builds skip it)
- Nothing hourly-billed while idle. Only the task bills, while it runs.
- `s3://<lake>/mlflow/tracking/mlflow.db`: copy of the MLflow tracking DB that the Fargate task reads (`make mlflow-push`).
- `s3://<lake>/serving/<export_id>/`: Parquet exports of the serving tables (about 1.7 GB each, mostly `provider_years`), and `serving/latest.json`. The latest (`20261220T035555Z-db7806a3`, M7) includes `guidance_docs` and `guidance_chunks`.
- `s3://<lake>/raw/guidance_docs/<doc_id>/`: the 91 OIG guidance originals (29 MB) with a `meta.json` each (M7).
- **M8, applied 2026-12-22 with the owner's OK** (details in "M8 results"):
  - kept through `app-down` (free or cents): security groups for the VPC link, API, worker and RDS; the RDS subnet and parameter groups; secrets `mpr-dev/app/config`, `mpr-dev/app/anthropic`, `mpr-dev/db/passwords`; per-service IAM roles; log groups; the private web bucket `mpr-dev-web-<account>` behind CloudFront `E25442YNN1GO5J` (https://d1ug7fvpl0qoiy.cloudfront.net); the worker error alarm; the FARGATE_SPOT capacity provider; a 30-day expiry on `exports/` in the lake
  - **while the app is up (about $1.30/day):** RDS `mpr-dev-db` (PostgreSQL 17, db.t4g.micro, 20 GB gp3), ECS services `api` and `worker`, API Gateway HTTP API `mpr-dev-api` with its VPC Link, Cloud Map namespace `mpr-dev.internal`, the API 5xx alarm
  - what is deployed is recorded in `infra/terraform/environments/dev/deploy.auto.tfvars` (git-ignored): image tags, `app_enabled`, `app_installed`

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
- Built in M5:
  - `ML.SCORES` (3,786,375 rows: 2022, 2023, 2024 from scoring run `93efcf39…`), `ML.SCORE_RUNS`, `ML.MODELS`
  - `OPS.FEATURE_DRIFT`, `OPS.SOURCE_FRESHNESS`, `OPS.LIVE_CHECK_PROVIDERS`, `OPS.DBT_RESULTS`, `OPS.PIPELINE_RUNS`
  - `SERVING`: tables `PROVIDER_RISK` (1,296,739), `PROVIDER_SCORES` (3,786,375), `PROVIDER_YEARS` (11,667,791), `PEER_GROUPS` (5,089); views `MODEL_INFO`, `DATA_FRESHNESS`, `PIPELINE_RUNS`, `DBT_RESULTS`, `LIVE_CHECK`, `LIVE_CHECK_PROVIDERS`, `FEATURE_DRIFT`
- Built in M7:
  - `CLEAN.GUIDANCE_DOCS` (91 OIG documents) and `CLEAN.GUIDANCE_CHUNKS` (2,906 passages with `VECTOR(FLOAT, 384)` embeddings, the source of record), written by the `guidance_docs` asset
  - `SERVING.GUIDANCE_DOCS`, `SERVING.GUIDANCE_CHUNKS` (exported to Postgres)
  - nine views in `AGENT` (the allow-list for Ask the data): `PROVIDERS`, `PROVIDER_BILLING`, `PROVIDER_RISK_HISTORY`, `EXCLUSIONS`, `EXCLUSION_TYPES`, `PEER_GROUPS`, `STATE_SUMMARY`, `SPECIALTY_SUMMARY`, `LIVE_CHECK`. `AGENT_READER` reads them; it was checked that it cannot read SERVING or CLEAN or create anything.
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
- Docker Compose Postgres (`make pg-up`, pgvector image, 127.0.0.1:5432, volume `mpr_pgdata`) holds schema `serving` loaded from the latest export (with `guidance_chunks` as a pgvector column, HNSW index) and schema `app` (migrations 0001, 0002).
- App images (M7): `mpr-worker:local` 2.39 GB (torch CPU 705 MB, the embedding model 88 MB), `mpr-api:local` 416 MB, `mpr-web:local` 93 MB.
- Docker image `mpr-pipeline:8291740e7177` (linux/arm64, 1.97 GB) built by `make pipeline-image`.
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

# M5
make pg-up                         # local Postgres (pgvector) on 127.0.0.1:5432
make score                         # scoring_job; skipped if nothing changed (FORCE=1 re-scores)
make monitor                       # source freshness + live check
make export                        # dbt serving -> s3 serving/<export_id>/ -> local Postgres (~15 min from the laptop)
make pg-load                       # rebuild local Postgres from the latest export, no Snowflake
make monthly                       # the whole monthly_job, as EventBridge runs it
make mlflow-push                   # copy mlruns/mlflow.db to the lake (the Fargate task reads it)
make pipeline-image                # build the ARM64 image, tag = current commit (needs a clean tree)
make pipeline-run-local JOB=...    # run the image locally like ECS (key as env var, short-lived AWS creds)
make tf-plan PIPELINE_TAG=<commit> # plan with that image; make tf-apply applies the saved plan
make pipeline-push / pipeline-run-aws / pipeline-logs   # after the apply

# M6
make stack-up                      # postgres + api + worker + web: http://localhost:8080 (MASK_PROVIDER_NAMES=true for demos)
make create-user EMAIL=you@example.org NAME="Your Name"   # asks for a password (12+ characters)
make stack-down                    # stop it (the data stays in Docker volumes)
make api-dev / worker-dev / web-dev   # or run each piece with reload (web on :5173)
make web-test                      # tsc + vitest + build
make e2e                           # Playwright smoke test (BASE_URL=http://localhost:8080 for the stack; SCREENSHOTS=1)
make dagster-ui                    # optional Dagster UI in Docker on :3000

# M7
make guidance                      # OIG catalogs -> raw/guidance_docs -> passages + vectors (Snowflake) + AGENT views (~2 min)
make export                        # carries guidance_chunks to Postgres (pgvector) with the rest
make ai-eval                       # retrieval + checker evaluation, no LLM -> docs/ai_eval.md
make ai-eval PART="ask brief"      # the LLM parts (needs ANTHROPIC_API_KEY in .env; Snowflake for ask)
make stack-up                      # the worker offers Ask the data and briefs when it has the key
SCREENSHOTS=1 make e2e BASE_URL=http://localhost:8080   # with MASK_PROVIDER_NAMES=true; AI shots go to docs/screenshots/m7

# M8 (AWS app; docs/RUNBOOK.md has the details)
make app-status                    # what is deployed, the URL, the ECS services
make app-down / make app-up        # take it down (final snapshot) / bring it back (restore), each asks first
make deploy                        # new version: build + push images, plan, ask, apply, web
make app-destroy / make app-install   # remove everything the app keeps ($0) / put it back
BASE_URL=https://d1ug7fvpl0qoiy.cloudfront.net npx playwright test --workers=1   # in apps/web, with DEMO_USER_* from .env
```

344 Python tests, 138 dbt CI checks, 5 web unit tests and 2 Playwright tests pass in M7 (249, 118, 5, 1 in M6); ruff, mypy and tsc are clean. Every job run through `mpr_pipeline.run` lands in `MPR.OPS.PIPELINE_RUNS`.

Terraform commands go through the Makefile, which sets `AWS_PROFILE=mpr` for Terraform only. Pipeline commands take `AWS_PROFILE=mpr-pipeline` from `.env`.

## Deviations from the brief (all approved by the owner: 10–13 on 2026-12-16, 14–17 on 2026-12-19, 18–30 on 2026-12-22)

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
9. NPI matching covers fraud-related individuals excluded on or after 2022-01-01 (the dev label windows). M4 extends `excluded_since` to 2014-01-01: about 8,300 more API calls, about 70 minutes, once. Entities (NPI-2) are not matched. Since M5 the default is "1 January after the earliest billing year loaded" (2014-01-01), so the monthly run keeps the M4 scope.
10. **(M5) Retraining is not part of the monthly run.** The brief's monthly flow says "training / scoring". New labels arrive once a year (each February), the split must move forward, and a new model should be reviewed before it ranks providers. So the monthly run flags **"retraining due"** on the data health page (source `labels`). Training stays a laptop step (`make train-all`), and `python -m mpr_ml.registry promote <version>` moves `@champion` and uploads the tracking DB. The next monthly run then re-scores on its own.
11. **(M5) No RDS until M8.** In AWS the export stops at S3 (`serving/<export_id>/`). The same export loads into the local Docker Postgres (`make export`, or `make pg-load` without Snowflake). In M8, RDS gets loaded by the same step.
12. **(M5) Dagster runs inside the Fargate task, with no Dagster UI or daemon in AWS.** Those would be always-on services. The task runs `python -m mpr_pipeline.run monthly_job` in-process. Run history is in `OPS.PIPELINE_RUNS` (status, duration, credits) and CloudWatch Logs. The Dagster schedule `monthly_refresh` exists for a laptop running `dagster dev`, but it's off by default so the two never run the same month.
13. **(M5) MLflow tracking stays a SQLite file.** The task reads a copy at `s3://<lake>/mlflow/tracking/mlflow.db`. The laptop is the only writer, through `make mlflow-push` or `registry promote`.
14. **(M6, approved) The worker's M6 job is a CSV export.** The brief's worker jobs are the AI ones (briefs, "Ask the data", M7). M6 has no AI, so the queue is shown working with a useful non-AI job: the filtered risk list as a CSV work list, with the disclaimer as its first line. M7 adds its jobs to the same queue.
15. **(M6, approved) A privacy-safe demo mode** (`MASK_PROVIDER_NAMES=true`) replaces names, the shown NPI, city and ZIP with stable pseudonyms in every API response and export. The screenshots use it. A risk tier next to a real person's name, in a file that might one day be public, reads like an accusation. Off by default: investigators see real data.
16. **(M6, approved) Frontend versions:** React Router 7, TanStack Table 8, TypeScript 5.9 and Vite 7 are pinned instead of the newest majors (8, 9, 7, 8), whose APIs are new. Light theme only.
17. **(M6, approved) Sessions:** the token lives in sessionStorage (closing the tab signs out) and expires after `JWT_EXPIRES_MINUTES` (60); there are no refresh tokens. Users are created with `make create-user`; there is no sign-up page.
18. **(M7, approved) RAG corpus = OIG catalogs only (91 documents).** PLAN.md also listed the CMS MLN booklet "Medicare Fraud & Abuse", but no CMS catalog page links to it (checked `cms.gov/fraud` and the MLN compliance pages), and the rule is to discover URLs from catalogs. 4 of the 91 are scanned PDFs without a text layer: listed, not searchable (no OCR).
19. **(M7, approved) Embedding model `all-MiniLM-L6-v2` (384 dimensions)**, chosen on the evaluation over `bge-small-en-v1.5`: equal or better on both retrieval tests, about 3 times faster to embed on a CPU, smaller. Changing it later re-embeds automatically (the asset compares models).
20. **(M7, approved) The API never holds the LLM key.** Only the worker gets `ANTHROPIC_API_KEY`; it registers the `ask` and `brief` jobs only when it can run them and publishes them in `app.workers` heartbeats. The app shows AI features only while such a worker is alive. Without a key, the app works and the AI features are hidden.
21. **(M7, approved) Briefs never send identity to the LLM.** Facts contain no name, NPI, address or city; the brief says "the provider". In demo mode, Ask the data results are masked before the LLM writes the answer.
22. **(M7, approved) Additions beyond the brief:** (a) the Ask the data answer is checked like a brief: a sentence whose number is not in the query result is removed; (b) a per-investigator cap of 100 AI jobs per 24 hours (`AI_DAILY_JOBS_PER_USER`); (c) verdict language ("committed fraud", "is guilty", ...) is removed from briefs and answers.
23. **(M7, approved) Schema retrieval at view level, top 4 views to the LLM (6 on the retry).** With 9 views every question's views are in the top 4 (eval). It keeps prompts short now and scales when views are added.
24. **(M7, approved) The worker image is 2.4 GB** because sentence-transformers needs torch (CPU-only wheels; the CUDA build would be several GB more). For M8: about 0.7 GB compressed in ECR (a few cents a month) and a slower first pull on Fargate. A lighter ONNX runtime would need a different library than the brief's sentence-transformers.

25. **(M8, approved) Deploys run from the laptop; GitHub Actions does CI only.** `make deploy` builds the arm64 images, pushes them, applies the new task definitions and publishes the web build. Deviation 7's AWS-side options (CodePipeline / CodeBuild with a GitHub connection, Amplify) were not tried: they pull from GitHub, and nothing is pushed (the owner's rule). They can be revisited once the repository is on GitHub.
26. **(M8, approved) The worker runs on regular Fargate**, not Spot: Fargate Spot for ARM64 tasks wasn't verified on this account. `worker_use_spot = true` switches it (about 70% less for the worker).
27. **(M8, approved) Demo mode is on in AWS** (`mask_provider_names = true`): a public URL should not show a risk tier next to a real person's name. Set it to false in `terraform.tfvars` for real use.
28. **(M8, approved) CI covers the brief's list except Playwright**, which needs a running stack with data; it runs against the live site instead (`--workers=1`). CI builds the images for amd64 to check the Dockerfiles; the deployed arm64 images are built on the laptop.
29. **(M8, addition the owner asked for) `make app-destroy` / `make app-install`** remove and restore what `app-down` keeps (secrets, roles, snapshots, app images), so the app can cost $0. App secrets have no recovery window, so their names can be reused at once.
30. **(M8, approved) Interactive API docs are off in AWS** (`API_DOCS=false`); they stay on locally.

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

## M5 progress (2026-12-15)

Branch `m5-production` (from `m4-models`). AWS plan checked first: `aws freetier get-account-plan-state` returned **FREE, ACTIVE, $120 credits, ends 2027-06-15**.

**Built** (steps 1–6 of the M5 plan):

| Piece | Where | What it does |
|---|---|---|
| Batch scoring | `ml/src/mpr_ml/scoring.py`, `pipeline/.../assets/scoring.py` | Scores every year after the champion's training years: score, rank, percentile, tier (top 1% high, next 4% elevated) and 3 SHAP reasons. Skipped when model + features are unchanged (HASH_AGG fingerprint). Writes `ML.SCORES` (history), `ML.SCORE_RUNS`, `ML.MODELS`, and PSI drift in `OPS.FEATURE_DRIFT`. |
| Registry access | `ml/src/mpr_ml/registry.py` | Loads `mpr-fraud-risk@champion`. Local SQLite tracking DB, or its lake copy in Fargate. `show` / `push` / `promote`. |
| Monitoring | `pipeline/.../monitoring.py`, `assets/monitoring.py` | `source_freshness`: LEIE, supplements, CMS incl. a live catalog check for a new year, NPI cache, labels ("retraining due"), scores. `live_check`: prospective + retrospective. dbt results of every invocation go to `OPS.DBT_RESULTS`. |
| Run log + credits | `pipeline/.../run.py` | `python -m mpr_pipeline.run <job>`, the entry point locally and in Fargate. Writes `OPS.PIPELINE_RUNS`. Estimates credits from the run's own query history; back-fills metered credits on later runs. Exits non-zero on failure. |
| Serving layer | `dbt/models/serving/` | Tables `provider_risk`, `provider_scores`, `provider_years`, `peer_groups`; views over ML/OPS for the model page and data health. 118 dbt CI checks with new fixtures. |
| Export | `serving_export.py`, `postgres_load.py`, `assets/export.py` | SERVING → `s3://<lake>/serving/<export_id>/*.parquet`, read as the read-only APP_EXPORT role. Then Postgres: per table, create `__new`, COPY, keys and indexes, swap, all in one transaction (a failed load keeps the old table). `make pg-load` rebuilds Postgres from S3 with no Snowflake. |
| Schedules and jobs | `definitions.py` | `scoring_job`, `monitoring_job`, `export_job`, `monthly_job` (everything; CMS `all_years` = the monthly check for a new year). Dagster schedule `monthly_refresh` (12th, 09:00 UTC), off by default. |
| Container | `pipeline/Dockerfile`, `.dockerignore`, `infra/scripts/` | ARM64 image, non-root, dbt manifest baked in, no keys or state inside (checked). The Snowflake key arrives as the env var `SNOWFLAKE_PIPELINE_PRIVATE_KEY` (an ECS secret), written to a 0600 temp file and removed from the environment. |
| Terraform | `modules/network`, `modules/data-pipeline/task.tf`, `modules/monitoring` | VPC, public/private subnets, S3 gateway endpoint, pipeline SG (443 out only); ECS cluster, ARM64 task definition 2 vCPU / 8 GB, least-privilege execution, task and EventBridge roles; cron rule; SNS email alerts for task failure, failure to start, and schedule invocation failures. |
| Local Postgres | `infra/docker-compose.yml` | `pgvector/pgvector:0.8.1-pg17` on 127.0.0.1:5432 |

**Local results (laptop, against Snowflake and the lake):**
- **Scoring:** 2022 / 2023 / 2024 = 1,230,293 / 1,259,343 / 1,296,739 provider-years in 4.3 minutes, about 0.08 credits. About 100,000 distinct scores per year. 2024 tiers: 12,968 high, 51,873 elevated.
- **Reproduces M4:** the stored 2023 scores, re-ranked over the evaluation population, give 14 of 62 positives in the top 1%, the same as the test result.
- **Reasons:** the top 2024 providers' first reason is "Medicare payment was down 70–87% from the year before" (the billing-collapse pattern). 1,289,451 providers have 3 reasons, 16 have none.
- **Re-run:** skipped in about 10 seconds (same fingerprint).
- **Drift 2024 vs 2023:** all features stable (largest PSI 0.018); score PSI stable.
- **Live check (retrospective, 23 supplement months, 2025-01 to 2026-11):**
  - 2,335 new fraud-related exclusions; 695 with an LEIE NPI; 55 billed in 2024.
  - Of those 55: median percentile 93.0, 6 in the top 1% (about 11×), 21 in the top 5% (8×), 35 in the top 10% (6×).
  - Non-fraud new exclusions rank high too (15 of 112 in the top 1%).
  - The first prospective month is the "12-2026" file (around 2027-01-10). Details are in the model card.
- **Freshness:** all six sources "ok". CMS catalog 2013–2024 = loaded. Labels: 2023 is the latest labelable year, so no retraining is due.
- **Export:**
  - Sizes: `provider_risk` 126 MB, `provider_scores` 50 MB, `provider_years` 1.5 GB (11.7 M rows × 24 columns, mostly incompressible floats), the rest under 1 MB.
  - From the laptop the upload takes about 10 minutes. From Fargate it should take seconds.
  - Postgres load: `provider_risk` 22 s, `provider_scores` 16 s, `provider_years` 223 s, the rest about 1 s each.
- **Tests:** 222 Python tests (29 new, including a real Postgres swap/rollback test against the Docker DB) and 118 dbt CI checks pass. ruff and mypy are clean.

**Problems found and fixed while testing:**
1. On a fresh database the serving views failed, because their OPS tables didn't exist yet. The dbt asset now creates all M5 tables first.
2. The M4 results report contains NaN (recall for groups without positives). Postgres `jsonb` rejects it, so reports are cleaned to null on load.
3. `count` on an SNS ARN known only after apply (Terraform). Replaced with a static flag.
4. Scoring memory: reasons are now turned into JSON chunk by chunk.
5. **Found by the container test: scoring never skipped.** Each dbt rebuild recomputes peer statistics with parallel float sums, so about 450 feature values per year change in the last bit. Scores move by about 1e-19 and no rank changes, but `HASH_AGG` over the feature table differed every month. The fingerprint now hashes the inputs instead (`CLEAN.PROVIDER_YEAR` for years t-1..t, which is only casts and joins) plus the feature code (feature SQL, macros, catalog, `dbt_project.yml`).
6. **Found by the container test: out of memory.** The first container `monthly_job` was killed (exit 137) at the 7.75 GB Docker limit while scoring 2024, so it would also have failed in the 8 GB task. Each year is now fetched as Arrow with float32 numerics (one year peaks at 2.6 GB instead of 3.7 GB) and freed before the next.
7. A killed run left score rows without a `SCORE_RUNS` row, and a run-log row stuck at "running". The next run now deletes such rows (older than 6 hours) and marks the run "lost". The killed test run was cleaned up by hand: 2,489,636 orphan rows deleted, its run marked "lost".
8. `serving.provider_scores` keeps only the latest complete run per model version, so identical re-scores don't grow the export. `ML.SCORES` keeps every run.

**Container test (`make pipeline-run-local`, image `8291740e7177`, same command as the Fargate task):**
- `scoring_job`: success in 0.3 minutes. The key came in as an env var, the tracking DB was pulled from S3, the champion loaded, and scoring was skipped (unchanged).
- `monthly_job`, first try (image `8a8c83123354`): ingest, dbt and NPI matching OK, then **killed for out of memory while scoring 2024**. It also showed that scoring never skips. Problems 5–7 above.
- `monthly_job`, second try (image `8291740e7177`): **every pipeline step succeeded in 30.9 minutes, about 0.33 Snowflake credits.**

  | Step | Time |
  |---|---|
  | ingest: CMS catalog check, LEIE + supplements | about 1 minute, nothing new |
  | dbt | 9.5 minutes in 6 invocations, all tests pass |
  | NPI matching | 20 s, all cached |
  | scoring | 6.5 minutes, re-scored once because the fingerprint format changed |
  | live check + freshness | 15 s |
  | dbt serving | 1 minute |
  | export to S3 | 9.6 minutes, almost all of it uploading `provider_years` (1.47 GB) from the laptop |
  | Postgres | `provider_risk` 21 s, `provider_scores` 17 s, `provider_years` 139 s |

  - Then the Postgres step failed with `ExpiredToken`: the container's cached role-chain credentials (at most 1 hour) ran out. That is a local test artifact; ECS refreshes task-role credentials itself, and the script now prints when they expire.
  - `make pg-load` then loaded all 11 tables from that run's export (3 minutes). The local Postgres database is 5.3 GB (`provider_years` with indexes is 3.2 GB).
  - The failure was recorded in `OPS.PIPELINE_RUNS` as it should be, with status, failed step and error.
  - **Memory (`docker stats`):** about 0.7 GB through ingest and dbt; scoring climbs year by year to **6.06 GB** at 2024; export about 2.9 GB; Postgres load about 4.9 GB. So the task gets **12 GB** instead of 8 (2 vCPU allows up to 16), which leaves room for a fourth CMS year. About $0.014 more per hour.
  - No secrets in the logs (checked for key material, AWS keys and passwords). The CloudWatch log volume is about 160 KB per run.

**Terraform plan (saved as `infra/terraform/environments/dev/tfplan`; nothing applied):** 33 to add, 0 to change, 0 to destroy.
- network (16): VPC 10.40.0.0/16, internet gateway, 2 public + 2 private subnets, 2 route tables + 4 associations, S3 gateway endpoint, emptied default SG, pipeline SG + its HTTPS egress rule
- data-pipeline (14): ECS cluster `mpr-dev` (no Container Insights), log group `/ecs/mpr-dev/pipeline` (30 days), 3 roles + 2 inline policies + 1 attachment, task definition `mpr-dev-pipeline` (ARM64, 2 vCPU, 12 GB, image `mpr-dev/pipeline:8291740e7177`), monthly rule + target, failure rule + target, schedule-failed alarm
- monitoring (3): SNS topic `mpr-dev-alerts`, its policy, an email subscription to the budget address (it must be confirmed from the email AWS sends)

**Monthly cost of the plan** (us-east-2 prices from PLAN.md section 10):

| Item | When billed | Estimate |
|---|---|---:|
| VPC, subnets, route tables, internet gateway, S3 gateway endpoint, security groups | free | $0.00 |
| ECS cluster, task definition, EventBridge rules, IAM, SNS email (1,000 free per month) | free | $0.00 |
| CloudWatch alarm (1 standard alarm; the always-free tier covers 10) | monthly | $0.00–0.10 |
| ECR: the pipeline image, about 0.6–0.7 GB compressed (lifecycle keeps 5) | monthly | $0.07–0.35 |
| CloudWatch Logs: a few MB per run | monthly | < $0.01 |
| S3 `serving/` exports: about 1.7 GB each, kept 180 days by the lifecycle rule | monthly | $0.04 per export, up to about $0.24 |
| **Per run:** Fargate ARM64 2 vCPU / 12 GB ($0.1075/h) + public IPv4 ($0.005/h), about 25–45 minutes (20–30 when scoring is skipped) | per run | **about $0.05–0.09** |
| **Total, with one monthly run** | | **about $0.20–0.80 per month** |

Nothing in the plan is billed by the hour while idle. No NAT gateway, load balancer, RDS or ECS service. Snowflake: the full container run used about 0.33 credits with a re-score; a month without a re-score should be about 0.25.

## M5 AWS run (2026-12-16)

With the owner's OK:
- **Pushed** `mpr-dev/pipeline:8291740e7177` (440 MB compressed).
- **Applied** the 33-resource plan.
- **Started** the task once with `make pipeline-run-aws`.

**Result: success, exit code 0.**

| | |
|---|---|
| Task | `59c43271…`, ARM64, 2 vCPU / 12 GB; requested 20:19:14 UTC, running at 20:19:56 (image pull 42 s), stopped 20:45:02 |
| Pipeline run | `0fbae38c-0145-4dc5-a961-e61ccff84ef7`, `monthly_job`, env `aws`: **success in 24.4 minutes** (`OPS.PIPELINE_RUNS`) |
| Snowflake | **about 0.31 credits** (estimated from the run's query history; the metered value is filled in by the next run, 3+ hours later) |
| AWS cost | **about $0.05**: Fargate 0.43 h × (2 × $0.03238 + 12 × $0.00356) = $0.046, plus public IPv4 $0.002. ECR pull, S3 through the gateway endpoint and inbound downloads are free. Logs 177 KB. |
| Output | export `serving/20261216T204319Z-0fbae38c/` (11 tables, 1.65 GB) and `serving/latest.json`; `ML.SCORES` unchanged |
| Logs | CloudWatch `/ecs/mpr-dev/pipeline` (30 days): `make pipeline-logs`, or `aws logs tail /ecs/mpr-dev/pipeline --since 1d --profile mpr`. No secrets in them (checked). |

**Step timings** (from the logs):

| Step | AWS | Note |
|---|---|---|
| ingest (CMS catalog, LEIE + supplements) | 42 s | nothing new |
| dbt step 1 (staging, seeds) | **9 min 47 s** | 24 s locally; slowed by the OCSP problem below |
| raw loads | 4 s | nothing new |
| dbt step 3 (clean, features, leakage test) | 10 min 0 s | 8.4 min locally; the first 2 minutes were still slowed |
| NPI matching | 17 s | all cached |
| scoring | 10 s | **skipped: "model and inputs unchanged"** (the container run scored the same inputs). The fingerprint fix works. |
| live check, freshness, dbt serving | about 1.5 minutes | all ok |
| export to S3 | 72 s | `provider_years` 1.47 GB in 50 s (461 s from the laptop) |
| Postgres | skipped | no RDS until M8 |

Without the OCSP stall, a month like this one should take about 13–14 minutes, cost about $0.03 in AWS and about 0.25 Snowflake credits.

**Problems found in AWS and what was done:**
1. **OCSP on port 80 (fixed and applied, 1 free rule).** The Snowflake connector checks certificate revocation (OCSP) over HTTP port 80, for Snowflake and for its S3 stage; Snowflake lists this as required. The security group allowed only 443, so each new connection waited for OCSP timeouts before failing open: minutes per step. Adding an egress rule for TCP 80 (`pipeline_http_ocsp`) took effect on the running task at 20:32:51, and the rest of the run was fast. Inbound is still closed.
2. **CloudWatch dropped a few lines (fixed; applied 2026-12-16 with the owner's OK).** The lines between the `live_check_providers` export and `RUN_SUCCESS` (the `feature_drift` export, the end of the export step, the Postgres skip) are missing in CloudWatch. They are present in the local container log. ECS defaults to the non-blocking log mode with a 1 MB buffer. The task definition now asks for `max-buffer-size = 25m`. Applied: task definition revision 2 (`mode = non-blocking`, `max-buffer-size = 25m`), and the monthly rule now starts revision 2. The outcomes of the first run were checked directly instead: all 11 tables are in the export, and the run log shows success.
3. **Build attestations (fixed for the next build).** Docker added an attestation manifest, so the push created 3 ECR entries. The "keep last 5" lifecycle counts them, so after 2 pushes it could expire part of a live image. `make pipeline-image` now builds without attestations.

**Alerts:** the SNS email subscription was confirmed by the owner on 2026-12-16 (checked with the CLI), so failure alerts are delivered.

## Open for the owner (M5 checkpoint, all settled except the Snowflake and GitHub items)

1. ~~Go-ahead for M6~~: given 2026-12-16.
2. ~~Confirm the M5 choices (Deviations 10–13)~~: approved as recommended, 2026-12-16.
3. ~~Apply the log-buffer fix~~: applied 2026-12-16 (task definition revision 2).
4. ~~Confirm the alert email subscription~~: done 2026-12-16.
5. **Snowflake trial ends about 2027-01-28.**
   - The 2027-01-12 scheduled run is covered by the trial.
   - Before February: pay-as-you-go (about 0.25–0.3 credits a month) or turn the schedule off (`pipeline_schedule_enabled = false`, then apply). Otherwise the 2027-02-12 run fails and emails an alert.
6. ~~Optional M5b~~: **deferred by the owner on 2026-12-16 ("later").** After the Snowflake trial ends (about 2027-01-28) it needs Snowflake on pay-as-you-go (roughly 3–6 credits for the load), because the 116 M rows are loaded and joined in Snowflake.
7. **GitHub:** whether and how to push. Nothing is pushed; `m5-production` holds everything.

## M6 results (checkpoint, 2026-12-16)

Branch `m6-app` (from `m5-production`). Everything runs locally; nothing changed in AWS.

**Built:**

| Piece | Where | What |
|---|---|---|
| API | `apps/api` (FastAPI) | `/api/auth/login` (argon2 hashes, HS256 JWT), `/api/meta`, `/api/providers` (filters, name/NPI search, whitelisted sort, pagination), `/api/providers/{npi}` (profile), `/api/peers/groups` + `/distribution`, `/api/model`, `/api/health`, `/api/jobs` (CSV exports, status, download, owner-only), `/healthz`. Reads only Postgres. |
| App schema | `apps/api/migrations` (Alembic), `libs/common/models.py` | schema `app`: `users`, `jobs`. The `serving` tables stay the pipeline's. `python -m mpr_api.cli migrate / create-user / set-password`. |
| Job queue | `libs/common/jobs.py` | `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1)`; 3 attempts (2 retries) with backoff 10 s, 40 s; stale-job requeue; duration, cost and tokens per job |
| Worker | `apps/worker` | claim, run, record; graceful SIGTERM; `provider_export` writes the CSV to storage (`./data` locally, a Docker volume in Compose) |
| Web | `apps/web` | React 19 + TypeScript + Vite, Tailwind 4 + shadcn/ui, TanStack Query/Table, Recharts. Pages: sign-in, risk list, provider profile, peer explorer, model, data health. The disclaimer is on the list and the profile. Chart pages are lazy-loaded. |
| Stack | `infra/docker-compose.yml` | postgres + api (runs migrations) + worker + web (nginx: static app, same-origin `/api`, security headers) + optional Dagster UI. `make stack-up` serves http://localhost:8080. |

**Tests:**
- 249 Python tests. 26 are new: API routes, auth, filters, export end to end and ownership, queue locking, retries, stale jobs and the worker loop. They run against a throwaway Postgres loaded from the dbt CI build by the real loader.
- 118 dbt CI checks; 5 web unit tests (Vitest).
- The Playwright smoke test passes against the Compose stack. It signs in (and rejects a wrong password), works the list, filters, exports, then opens the profile, peer explorer, model and health pages.
- ruff, mypy and tsc are clean.

**Screenshots** (demo mode, `docs/screenshots/m6/`): `01-login`, `02-risk-list`, `03-risk-list-filtered`, `04-export-job`, `05-provider-profile`, `06-peer-explorer`, `07-model`, `08-data-health`.

**Speed** (local Docker, 1.3 M providers):

| Request | Time |
|---|---|
| risk list page | 0.2–0.4 s |
| name search (ILIKE over 1.3 M rows, no trigram index yet) | about 0.3 s |
| profile | 15 ms |
| peer distribution | 60 ms |
| `/api/meta` | 0.13 s; it was 3.4 s before it read `peer_groups` |
| CSV export of 1,248 rows | under 0.1 s in the worker |

**Problems found and fixed while building:**
1. `/api/meta` scanned the 1.3 M-row list: it now uses `peer_groups`.
2. The DuckDB `sum()` type differed from Snowflake's: `peer_groups` counts are cast to integer.
3. The model page sorted NULL aliases first: it now uses the latest record.
4. Screenshot review led to several UI fixes:
   - "top 0.00%" at the very top of the list
   - table overflow
   - ambiguous chart end labels
   - "NPI NPI"
   - base rate shown as 0.00%
   - jsonb reordering the model rows
   - overlapping table cells
5. The Compose worker couldn't write the root-owned volume (exports failed twice, then the third retry succeeded after the fix): the images now create `/data` for the app user.
6. The exported run log stayed "running" after a run that failed after its export: it is refreshed whatever the outcome.

**Disk on the laptop:**
- The Postgres volume is 9.2 GB: 5.3 GB of tables, plus 4 GB of write-ahead log pre-allocated by the earlier loads. The cap is now 1 GB (`max_wal_size`), and the extra space comes back as later loads reuse those files.
- The app images are about 0.9 GB (api 416 MB, worker 367 MB, web 93 MB).

**For M8 (noted, not done):**
- The lake policy and the worker's role need an `exports/` prefix (exports go to a local volume for now).
- `/api/docs` is public: protect or disable it.
- Rate-limit login at API Gateway.
- Add a trigram index for name search.
- The serving database is about 5.3 GB on a 20 GB RDS disk.
- **The pipeline image in AWS (`8291740e7177`) predates M6.** It lacks the `peer_groups` integer casts, the plain-English label text and the run-log refresh after failures. The scheduled run still works; push a new image and apply (a new task definition revision) when convenient.

**Open for the owner:**
1. ~~Go-ahead for M7~~: given 2026-12-19 ("keep the local Postgres": kept).
2. ~~Confirm deviations 14–17~~: approved 2026-12-19.

## M7 results (checkpoint, 2026-12-19; LLM evaluation 2026-12-20)

Branch `m7-ai` (from `m6-app`). Nothing changed in AWS.

**Built:**

| Piece | Where | What |
|---|---|---|
| Guidance corpus | `ai/src/mpr_ai/rag`, `pipeline/.../assets/guidance.py` | OIG's three catalog pages are parsed at run time (titles, collections, publication dates from the date headings; landing pages followed to the complete PDF): 91 documents, archived in `raw/guidance_docs/`. Text extracted (pypdf, BeautifulSoup), cut into ~200-word passages with 40-word overlap, embedded with MiniLM. Snowflake `VECTOR` table is the source of record; the export carries it to Postgres (pgvector, HNSW). Incremental: only new or changed documents are re-embedded. |
| Agent views | `dbt/models/agent` | 9 documented views in `MPR.AGENT`; `_agent.yml` is the allow-list, the LLM's schema and the retrieval documents. A test keeps the docs equal to the real columns. |
| Ask the data | `ai/src/mpr_ai/ask` | Schema retrieval (top 4 views) -> Claude writes one SELECT (structured output) -> sqlglot safety check (one query; only AGENT views or its own CTEs; no DML/DDL, `INTO`, `FOR UPDATE`, `TABLE(...)`, `LATERAL`, stages, `SYSTEM$`/`RESULT_SCAN`/`GET_DDL`...; row limit 500) -> Snowflake as `AGENT_READER` (30 s) -> one refine on rejection, error or no rows -> a short answer whose numbers must be in the result -> chart chosen from the result's shape. The investigator sees answer, chart, table and the exact SQL. |
| Briefs | `ai/src/mpr_ai/brief` | Facts computed from the serving tables (risk, reasons, history, billing, peers, exclusion status; no identity) + 5 retrieved passages (max 2 per document) -> Claude writes sentences with fact ids and verbatim quotes -> the checker keeps a sentence only if every number rounds correctly to a cited fact and every quote is in its cited passage (and shares content words with the sentence). Labelled "AI-generated, verified against data". |
| Worker + API | `apps/worker/.../ai.py`, `apps/api/.../routes/ai.py`, migration 0002 | `ask` and `brief` jobs on the existing queue (max 2 attempts). Logs: `app.llm_calls` (tokens, cost, latency per call), `app.ask_queries` (every SQL attempt, rows, credits), `app.ai_removals` (every removed sentence and why). Heartbeats in `app.workers`. Daily cap per user. AI usage on `/api/health`. |
| Web | `AskPage.tsx`, `BriefCard.tsx`, data health card | Ask page, brief card on the profile, AI usage card; all hidden without an AI worker. |
| Evaluation | `ai/src/mpr_ai/eval`, `make ai-eval` | Five parts; `docs/ai_eval.md`. |
| Images | Dockerfiles, Compose | Worker and pipeline images include `mpr_ai` and the baked embedding model (offline at run time). The agent's Snowflake key is a Compose secret. |

**Evaluation** (`docs/ai_eval.md`):

| Part | Result |
|---|---|
| Guidance retrieval, 30 cases, production pgvector search | recall@5 **100%**, recall@1 73%, MRR 0.83, 5.6 ms per search |
| Embedding models (in memory) | MiniLM recall@5 100%, MRR 0.834; bge-small 97%, 0.819 (and 3x slower to embed) |
| Schema retrieval, 50 questions, 9 views | needed views in the top 4: **100%**; top 1: 60% (random: 11%) |
| Brief checker, 30 providers, correct-by-construction briefs | **0 of 536** correct sentences removed |
| Brief checker, 7 kinds of planted errors | **2,403 of 2,410 caught (99.7%)**. All 7 misses: a changed small number that happened to round to another number in the same cited fact ("reason 4 of 3" accepted as a rounding of "3.9 services per beneficiary"). Kept as a documented limit: closing it would also reject correct roundings. |
| Ask the data, 50 questions vs independent answers (`claude-haiku-5-5`, effort medium) | **49 of 50 exact matches (98%)**, none needed the retry; p50 2.8 s, p90 3.8 s; $0.0256 in total, $0.0005 per question |
| The one miss (q26) | "How many organizations billed Medicare in 2024?": the agent returned both rows (individuals and organizations); the organization count (60,982) is right. Counted as a miss under the rule fixed in advance (same number of rows). |
| Answer checker on those 50 answers | 4 sentences removed (numbers not in the result) |
| Real briefs, 30 providers | **356 of 364 sentences kept (97.8%)**; 0 failed calls; p50 11.4 s; $0.050 in total, $0.0017 per brief; 18 of 30 briefs kept at least one guidance sentence |
| Why the checker removed the 8 | 5 cited a correct year to a fact that doesn't contain it (e.g. a model-reason fact), 2 attached a quote to a sentence that doesn't share its words, 1 quote not verbatim. All 8 were in summary or next steps; none had a wrong amount. |
| Planted errors in the LLM's own kept sentences | **1,704 of 1,704 caught (100%)** |

Before the key arrived, every LLM path was tested with a scripted fake LLM (end to end through the worker, Postgres, pgvector and the DuckDB copy of the agent views). The tests never see a real key (the test fixture blanks it).

**Screenshots** (demo mode, `docs/screenshots/m7/`): `01-ask-the-data` (answer, chart, table, SQL), `02-provider-brief` (13 of 13 sentences kept, sources linked), `03-data-health-ai` (AI usage card). Reviewing them led to fixes: SQL now shown formatted over several lines (it overflowed under the copy button), doubled card padding, the bar chart's label column, right-aligned number headers, thousands separators in answers, cost shown to $0.0001.

**Checked for real (no LLM involved):**
- `AGENT_READER` from the laptop and from inside the worker container (secret-mounted key): reads AGENT views; `SELECT` on SERVING/CLEAN fails to compile; `CREATE TABLE` is an access-control error.
- In the container, the baked model loads offline in 3.8 s; a pgvector search over 2,906 passages takes about 50 ms.
- `guidance_job`: 91 documents, 1.7 minutes, about 0.04 credits. Export with the guidance tables: 19.6 minutes from the laptop (mostly the 1.5 GB `provider_years` upload), about 0.08 credits.

**Cost:**
- Claude: `claude-haiku-5-5` at $0.10 / $0.50 per million input / output tokens. **Measured: $0.0005 per question, $0.0017 per brief.** Spent in M7: about **$0.09** (evaluation $0.076, screenshots and test runs $0.011, warm-up calls $0.002), so about $2.73 of the owner's $2.82 balance is left. Every call is logged in `app.llm_calls` and summed on the data health page.
- Snowflake in M7: about 0.17 credits on the pipeline warehouse and 0.05 on the agent warehouse on 2026-12-19; the evaluation on 2026-12-20 added about 0.12 (agent) and 0.04 (pipeline, the reference queries), metered as of 18:00 PT. The 120 agent queries executed for only 6.8 s in total: the bill is the 60-second resume minimum and the 60-second auto-suspend, so the per-query estimates in the app understate it. Total for the project: about 5.4 credits of the trial.
- AWS: 29 MB of guidance originals plus one more serving export (1.65 GB, expires after 180 days): a few cents a month. No hourly resources.

**Problems found and fixed while building:**
1. Old OIG HTML pages leave `<p>` unclosed, which `html.parser` nests: a letter came out as 9 words. Extraction now marks block boundaries and takes all text.
2. Archived compliance guides inherited the date of the last heading above them; dates now reset per catalog section, and undated documents take the first date in their text (marked "document text").
3. torch came from PyPI with CUDA on Linux because it was only a transitive dependency; it is now direct, so the CPU index applies.
4. dbt model names must be unique: the agent models are `agent_<view>`, and an alias macro keeps the Snowflake view names clean.
5. The guidance-index check had an ambiguous column (`embedding_model` in both tables): `brief` was silently not offered. Found by the worker test.
6. The pipeline Dockerfile listed only the M5 workspace members; its next build would have failed. All three images now list every member.
7. With the key in `.env`, one test picked it up: the test fixture now blanks `ANTHROPIC_API_KEY`, so tests never reach the real API.
8. The AI Playwright test matched "SQL that ran" in the page description too, so it didn't really wait for the new answer. It now waits for the running state, then the exact heading.
11. **UI polish before M8 (owner's request, 2026-12-20).** Split-screen sign-in page (brand panel with what the tool does and the disclaimer, form on the right); white sidebar with grouped navigation (Investigate / Model and data), the user and sign-out at the bottom (the empty top bar is gone) and a menu on narrow screens (they had no navigation before); Inter bundled with the app (`@fontsource-variable/inter`, OFL, no external font request); larger page titles; summary tiles on the risk list; a denser table. Then, on the owner's go: a one-line risk list (rank with "top x%" and last year on hover, long names and reasons truncated with the full text on hover; about 11 rows per screen instead of 7), a status summary at the top of Data health (sources, last run, dbt, AI), recent questions shown once each (last 8), and one disclaimer per page (the sidebar copy removed). No behaviour changes: both Playwright tests pass (one selector updated for the new summary). The M6 and M7 screenshots were regenerated with the new look.
10. **Scrambled guidance passages (owner's question, 2026-12-20).** Some Federal Register reprints print in columns, and the PDF reader can weave neighbouring columns together. Measured against a column-aware reader (pdfminer): **27 of 2,601 PDF passages (1%)** are badly scrambled (under 80% of their 5-word runs in column order), all in three 1998-1999 compliance guides (hospice, clinical laboratories, medical equipment). An earlier estimate of "about half the passages" was wrong. Switching readers fixed those pages but broke others (a two-column Q&A in the 2010 equipment telemarketing alert), so it was **not adopted**; the checker already rejects quotes from scrambled text. Recorded in docs/ai_eval.md limitations.
9. **Pipeline runs on the data health page (owner's question, 2026-12-20).** Metered credits gave every run the whole total of each hour it touched, so short runs in a busy hour were overstated (an 11-second run showed 0.30 credits; the Dec 15 column summed to about 4.3 against about 1.2 used). Each hour is now split across the runs active in it by their time in it; `python -m mpr_pipeline.run --recompute-metered` refilled all rows. Failed and lost runs now carry an operator note (new `NOTE` column, `python -m mpr_pipeline.run --annotate RUN_KEY "note"`), shown under the run on the page; the owner chose to keep the four Dec 15 test failures as history with notes (causes checked in the Dagster logs and `OPS.DBT_RESULTS`). Both commands refresh the latest export's `pipeline_runs` and Postgres in seconds.

**Open for the owner:**
1. ~~Add `ANTHROPIC_API_KEY`~~: added 2026-12-20; LLM evaluation and screenshots done.
2. Confirm deviations 18–24.
3. Optional, small: give every fact its year (e.g. "Model reason 1 of 3 for 2024: ..."), so the 5 citation slips above would be kept; then re-run `make ai-eval PART=brief` (about $0.05). Not done, to keep the evaluation as first measured.
4. **Snowflake trial (about 2027-01-28):** Ask the data queries Snowflake as `AGENT_READER`. After the trial it works only on pay-as-you-go (each question resumes the agent warehouse: at least 60 seconds, about 0.017 credits). Briefs, RAG and the rest of the app need no Snowflake.
5. Go-ahead for M8.

## M8 results (checkpoint, 2026-12-22)

Branch `m8-deploy` (from `m7-ai`). The owner approved the plan and the cost (about $40/month while up, about $1.30/day) on 2026-12-22 and plans to keep the app up for about 4 days: **take it down around 2026-12-26** with `make app-down`.

**Live:** https://d1ug7fvpl0qoiy.cloudfront.net (demo mode, names masked; the demo account is `DEMO_USER_EMAIL` from `.env`). The API is reached through CloudFront at `/api/*`.

| Piece | Where | What |
|---|---|---|
| Network | `modules/network` | Security groups: VPC Link → API on 8000 only; API, worker and pipeline → RDS on 5432; nothing else inbound. No NAT, no load balancer. |
| Database | `modules/database` | RDS PostgreSQL 17, db.t4g.micro, 20 GB gp3, private, encrypted, TLS forced, master password managed by RDS. `app-down` takes a final snapshot, `app-up` restores the newest. |
| API and worker | `modules/app` | Fargate ARM64 (0.25 vCPU / 0.5 GB and 0.25 vCPU / 1 GB) in public subnets with public IPs; one execution role and one task role per service; secrets injected by ECS; deployment circuit breaker with rollback. |
| API Gateway | `modules/app` | HTTP API → VPC Link → Cloud Map (SRV). Throttling 50 requests/s (2/s on sign-in). JSON access logs without query strings. |
| Web | `modules/frontend` | Private S3 bucket behind CloudFront (OAC), SPA routing function, security headers (CSP, HSTS, frame DENY, nosniff); `/api/*` forwarded uncached. |
| Alarms | `modules/monitoring` | API 5xx (≥ 5 in 5 minutes) and worker errors → the SNS email (subscription confirmed). |
| Database roles | `mpr_api.cli bootstrap-db` | `mpr_app` (API and worker: owns `app`, reads `serving`) and `mpr_loader` (pipeline: owns `serving`). The RDS master user is used only by the one-off bootstrap task. Rehearsed first on a scratch local database with a non-superuser master. |
| Deploy tooling | `Makefile`, `infra/scripts/` | `app-push`, `app-up`, `app-down`, `app-init`, `deploy`, `web-deploy`, `app-destroy`, `app-install`, `app-secrets` (`ROTATE=jwt\|db`), `app-password`, `app-status`. Plans are shown and confirmed before applying; deployed state is recorded only after a successful apply. |
| CI | `.github/workflows/ci.yml` | Lint, tests with a pgvector service, dbt on fixtures, Terraform fmt and validate, web typecheck / tests / build, image builds. Runs on GitHub for every push to `main` and every pull request. The first run (2026-12-22) found the AI evaluation sets missing from the repository (a `data/` ignore rule); with them committed, all six jobs pass. |
| Docs | `README.md`, `docs/RUNBOOK.md`, `docs/COSTS.md`, `docs/ROADMAP.md` | |

**Verification:**
- 348 Python tests, 138 dbt CI checks and 5 web unit tests pass; ruff, mypy, tsc and Terraform fmt / validate are clean.
- Live site, Playwright (also with both tests in parallel, once the worker loads its model at start): the smoke test (sign-in, filters, CSV export, profile, peers, model, data health) and the AI test (Ask the data from Snowflake, a brief with 13 of 15 sentences kept) pass. A wrong password and a missing token get 401; `/api/docs` is 404.
- Timings: RDS created in 9 minutes; the first data load took 9 minutes (11.7 M provider-year rows); risk list 0.23–0.44 s once warm.

**Found and fixed during M8:**
1. `create schema if not exists` needs CREATE on the database even when the schema exists: migrations and the loader failed as the RDS roles. Both now check first (found by the local rehearsal, which also caught a commit I broke while fixing it).
2. The worker's stale-job check ran outside its error handling: a database outage crashed it. It now backs off.
3. Partway through the first apply, EC2 started refusing the `aws login` session (`AuthFailure`) while other services accepted it. Fixed by signing in again to the project's account, under the right Builder ID (the owner has more than one AWS sign-in). RUNBOOK explains it.
4. RDS had never been used in the account: its service-linked role was created once (`AWSServiceRoleForRDS`).
5. Three settings AWS stores differently made every plan show changes: CloudFront's minimum TLS version (fixed at TLSv1 with the default certificate), `rds.force_ssl` (pending-reboot), an empty Cloud Map health check (not stored, so the service would be replaced). API Gateway also requires `$context.requestId` in access logs.
6. **The risk list took 8–25 s on RDS.** `order by rank asc nulls first` didn't match the rank indexes, so every request sorted 1.3 M rows from disk (the 1.1 GB table doesn't fit the instance's memory), and a fresh load had no visibility map for index-only counts. Fixed sort order plus `vacuum (analyze)` after each load: 0.23 s.
7. The first Ask-the-data question after a start took 51 s while the worker loaded the embedding model on 0.25 vCPU. The worker now loads it at start.

**Costs** (docs/COSTS.md): AWS usage before the app went up was $0.45 for December (all covered by credits; $0 before December). The app runs about $1.30/day while up and about $2/month while down. Snowflake: about 5.4 credits of the trial in total. Claude API: about $0.11 in total.

**Known gaps** (docs/ROADMAP.md): the API Gateway endpoint is reachable directly (behind auth and throttling, without CloudFront's headers); CloudFront uses its default certificate (TLSv1 minimum); no WAF; Playwright isn't in CI; the worker image is 2.4 GB (PyTorch).

**Open for the owner:**
1. ~~Confirm deviations 18–24 (M7) and 25–30 (M8)~~: approved 2026-12-22, with M8.
2. **Take the app down around 2026-12-26** (`make app-down`, or ask Claude). Later, `make app-destroy` removes the remaining $2/month.
3. **Snowflake trial (about 2027-01-28):** Ask the data and the monthly refresh need Snowflake. Before the 2027-02-12 run, either pay-as-you-go (about $1/month for the pipeline) or turn the schedule off (`pipeline_schedule_enabled = false`).
4. ~~GitHub: push or not~~: `main` pushed to the public repository on 2026-12-22; CI passes.
5. ~~Merging~~: `main` is `m8-deploy` since 2026-12-22.
6. Before 2027-06-15 (Free plan end): copy `raw/` from the lake to local disk and record a demo for the README.

## Working with the owner

- Stop at every milestone checkpoint and wait for an explicit go-ahead. Use one branch per milestone and small commits. Never push.
- Before any `terraform apply` that creates hourly-billed resources, show the plan and the monthly cost, and wait for OK. Mention the cost even for cheap applies. The owner is cost-conscious.
- The owner runs ACCOUNTADMIN SQL in Snowsight. Give exact click paths for the screen they show. Copying SQL to their clipboard with `pbcopy` works well. In Snowsight, Cmd+Enter runs one statement; Run All is under the ▾ next to ▶.
- Explain in plain language. The owner asks follow-ups to understand, and wants interview-ready explanations.
- The shell is zsh. Bash tool commands with heredocs or complex quoting sometimes trip a safety check. Use the Write and Edit tools for file edits instead.

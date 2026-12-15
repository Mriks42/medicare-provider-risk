# Project brief (original requirements)

This is the owner's original brief, kept here so every session works from the same requirements. Where the build differs from it, the reason is recorded in [PLAN.md](PLAN.md) section 13 and in [STATUS.md](STATUS.md) under "Deviations from the brief".

---

## Project

Name: "Medicare Provider Risk". Repo: medicare-provider-risk.

A production-style data + ML platform on AWS that ranks Medicare providers by fraud risk using public US government data, refreshed monthly, with a full-stack investigator web app and AI features. It's a prioritization tool for investigators, NOT a fraud verdict: say this everywhere (README, app, model card).

## Architecture

- S3 = data lake / landing zone (raw files kept permanently as an archive)
- Snowflake = data warehouse (RAW, CLEAN, FEATURES, ML, SERVING schemas), loads from S3 via an external stage, does the heavy monthly work via dbt
- Dagster = orchestration. In AWS it runs as an ECS Fargate scheduled task started monthly by EventBridge; locally it runs in Docker Compose.
- RDS Postgres = serving database for the app + job queue + pgvector
- Backend: FastAPI API on App Runner (reads ONLY Postgres) + a worker on ECS Fargate for slow jobs (briefs, "Ask the data")
- Frontend: React build on S3 + CloudFront
- Secrets Manager (all secrets), CloudWatch (logs, alarms), ECR (images), Terraform (all infrastructure), GitHub Actions (CI/CD)

Monthly flow: EventBridge → Fargate task (Dagster): download government data → S3 → Snowflake COPY INTO RAW → dbt (clean, features, labels) → training / scoring → scores in Snowflake → export app tables to RDS Postgres. The app keeps working when Snowflake is suspended or the trial ends.

Local development: Docker Compose (Postgres + pgvector, API, worker, web, Dagster UI) with a storage abstraction that writes to a local folder locally and to S3 in AWS, using a small slice of data.

## AWS rules (cost and security)

- My AWS account is new and on the Free plan (credits, 6 months). Check that every service you use is available on that plan; if not, tell me and propose an alternative.
- Use the same AWS region as my Snowflake account.
- NO NAT Gateway (too expensive): run Fargate tasks in public subnets with public IPs and tight security groups, or use VPC endpoints. RDS stays private; App Runner and the worker reach it via VPC connector / security groups.
- Smallest sizes everywhere: smallest RDS instance class, single-AZ, 20 GB, automated backups minimal; Fargate 0.25–0.5 vCPU; App Runner minimum instances.
- Before any terraform apply that creates resources billed hourly (RDS, App Runner, ECS services, CloudFront, load balancers), show me the plan and estimated monthly cost, and wait for my OK.
- Terraform: remote state in S3 with locking. An AWS Budgets alarm resource. Tags on everything. Separate modules (network, storage, data-pipeline, database, app, frontend, monitoring) and a way to tear down only the always-on app parts (make app-down / make app-up) to save money.
- GitHub Actions authenticates to AWS with OIDC (no long-lived AWS keys).
- Least-privilege IAM roles per component. No secrets in code, images, Terraform state outputs or logs; Secrets Manager in AWS, .env locally.
- CloudWatch alarms: pipeline task failure, worker errors, API 5xx.

## Data sources (official only, no Kaggle)

- CMS "Medicare Physician & Other Practitioners – by Provider" (one row per provider per year), from data.cms.gov, all available years. Later: "by Provider and Service" for richer features. Find official download URLs from the data.cms.gov catalog/API. Don't hardcode guessed URLs. Record the URL and release date of every file.
- OIG LEIE downloadable database from oig.hhs.gov, plus its record layout. Updated monthly. It contains only CURRENT exclusions (reinstated providers are removed), so archive every monthly download in S3 to build history from now on. Document this limitation.
- NPPES NPI Registry: use the official NPI Registry API to match LEIE entries that lack an NPI (respect rate limits, retry with backoff, cache results). Don't download the full NPPES file.
- OIG Special Fraud Alerts and related OIG/CMS compliance guidance documents, for RAG. Official sites only.

## Stack

- Python 3.11+, uv with a lockfile
- Dagster (dagster-dbt, dagster-snowflake, dagster-aws): assets, schedules, sensors
- Snowflake + dbt (dbt-snowflake). Keep SQL portable (Snowflake-only syntax in macros) and include a dbt-duckdb profile for CI and as a fallback.
- Snowflake loads from S3 via a storage integration + external stage. Write the Snowflake side in infra/snowflake/setup.sql and the AWS IAM role in Terraform, and explain the handshake steps to me clearly (IAM role ARN, STORAGE_AWS_IAM_USER_ARN, external ID).
- Data quality: dbt tests + Pandera
- ML: LightGBM, scikit-learn, Optuna, SHAP, MLflow (artifacts in S3). Build the training set (with negative downsampling) in SQL inside Snowflake and pull only that into Python. Write scores back to Snowflake.
- Backend: FastAPI + SQLAlchemy + Alembic over RDS Postgres; JWT login for investigators
- Job queue: Postgres-backed job table (SELECT ... FOR UPDATE SKIP LOCKED); the worker processes jobs, retries failures up to 2 times with backoff, and records status, duration and cost
- Frontend: React + TypeScript + Vite, Tailwind + shadcn/ui, TanStack Query/Table, Recharts. Modern B2B SaaS look (Linear/Stripe style), sentence case, no emojis.
- AI: Claude API via the anthropic SDK (ANTHROPIC_API_KEY, LLM_MODEL default claude-haiku-5-5)
- RAG: classic RAG only. Embeddings with sentence-transformers, stored in Postgres with pgvector (and a Snowflake VECTOR column as the source of record). Tell me if Snowflake Cortex is available on my account, but don't depend on it. No GraphRAG, no Neo4j, no Kafka.

## Repo structure

```
medicare-provider-risk/
├── pipeline/            Dagster: assets (ingest_cms, ingest_leie, npi_matching, guidance_docs,
│                        training, scoring, monitoring, export_serving), schedules, definitions
├── dbt/                 models (staging, clean, features, labels, serving), tests, profiles (snowflake + duckdb)
├── ml/                  train, evaluate, explain, reasons
├── ai/                  rag/, ask/, brief/, eval/
├── apps/
│   ├── api/             FastAPI
│   ├── worker/          job worker
│   └── web/             React
├── infra/
│   ├── terraform/       modules + environments
│   ├── snowflake/       setup.sql
│   └── docker-compose.yml
├── tests/
├── docs/                PLAN.md, MODEL_CARD.md, ai_eval.md, ROADMAP.md, RUNBOOK.md, COSTS.md
├── data/                gitignored, local dev only
├── .github/workflows/
├── Makefile
├── .env.example
└── README.md
```

Adjust only if you have a good reason, and tell me why.

## Snowflake security and cost (written in M0, I run the SQL myself)

infra/snowflake/setup.sql for me to run in Snowsight as admin: X-Small warehouse with AUTO_SUSPEND = 60 and AUTO_RESUME; a resource monitor with a monthly credit quota that suspends at 100% and notifies at 75%; roles PIPELINE_ROLE (read/write on the project database), APP_EXPORT (read-only on SERVING), AGENT_READER (read-only on allow-listed views, statement timeout 30 s); a service user with key-pair authentication; the S3 storage integration and external stage.

Never use ACCOUNTADMIN in code. Log credits used per pipeline run and show it on the data health page.

## Pipeline design

- Ingestion: download → S3 raw zone (s3://<bucket>/raw/<source>/<release>/, Parquet) → COPY INTO Snowflake RAW → verify row counts. Manifest table (source, URL, release date, S3 path, checksum, rows, loaded_at). Idempotent: skip files already loaded. In AWS, the Fargate task streams downloads to S3 and keeps nothing on local disk.
- dbt clean layer: types, standardized NPI and specialty, provider-year table. Tests: NPI not null, unique (npi, year), accepted values, row counts per year within expected ranges.
- LEIE → NPI matching: use the NPI when present. Otherwise match on name + state (+ specialty) via the NPI Registry API, with a confidence level. Report match rates; keep uncertain matches out of the labels.
- Exclusion types: read the LEIE record layout and propose which types count as fraud-related (e.g. program-related convictions, health care fraud) vs. not (e.g. license-only actions, defaulted loans). Labels use only fraud-related types; list the choice in the model card.
- Features (one row per provider-year): volumes, payments, services per beneficiary, payment per service, service mix, year-over-year changes, and PEER COMPARISONS (z-scores/percentiles within specialty + state and within specialty nationally). Every feature maps to a plain-English sentence.
- Labels (most important, follow exactly): for provider-year t, label = 1 if the provider got a fraud-related exclusion within 2 years after the end of year t. Features use ONLY year t and earlier. Drop provider-years at or after an exclusion date. Only use years whose full 2-year label window is observable with the current LEIE. Add tests proving no feature uses data from after year t.

## Modeling

- Split by year: train on earlier years, validate on the next, test on the latest year with a complete label window. Never tune on test.
- Models: (1) peer-outlier rule baseline, no ML; (2) logistic regression; (3) LightGBM (main); (4) Isolation Forest (unsupervised) for comparison.
- Imbalance: keep all positives, downsample negatives for training (start at 5–10%) with weights. ALWAYS evaluate on the full test year.
- Develop on 2–3 years first, then all years. Report training time, memory, and Snowflake credits.
- Metrics: precision and recall at top 100, top 500 and top 1%, PR-AUC with bootstrap 95% CI, lift over base rate, every model vs. the baseline. No accuracy.
- Explanations: SHAP top reasons → plain-English sentences from templates (no LLM).
- Fairness: flag rates and precision by state, specialty, urban/rural.
- Output: versioned model in MLflow + docs/MODEL_CARD.md (data, label definition, exclusion types, limitations: only caught providers are labeled, LEIE drops reinstated providers, billing data lags 1–2 years).

## Scoring, monitoring and serving

- Batch scoring: every provider for the latest year → ML.SCORES (npi, year, score, tier, percentile, top reasons, model_version, scored_at). Tiers by rank (e.g. top 1% = high).
- Monitoring: data freshness per source, dbt test results, feature drift, credits per run, and the LIVE CHECK: for providers newly excluded in each new LEIE download, what percentile did our latest model rank them at before? Store history.
- Export serving tables to RDS Postgres after each run.
- Schedule: monthly after the 10th (LEIE update); check CMS for new years monthly.

## Investigator app

- Provider risk list: filters (state, specialty, tier), top reason per row, sort, search by name/NPI. Click to open.
- Provider profile: details, billing over the years, charts vs. peers, risk history across model runs, top reasons, "Generate brief" button.
- Peer explorer: specialty + state → distribution with outliers.
- Ask the data: question box, answer, table/chart, the SQL that ran.
- Model page: test-year metrics vs. baseline, fairness, label definition, limitations.
- Data health page: last refresh per source, run status, dbt test results, credits per run, live-check history.

Show "prioritization, not a fraud verdict" on the risk list and profile.

## AI features

- "Ask the data": question → SQL over allow-listed read-only views in Snowflake as AGENT_READER with a row limit and the 30 s timeout. May refine once if the result is empty or errors. Schema retrieval: index the dbt docs and send only relevant tables to the LLM. Show the answer, a table/chart, and the exact SQL. Never writes. Log every question, SQL, rows returned and credits. Runs as a background job.
- Provider brief: the LLM gets ONLY the computed facts for that provider plus retrieved guidance passages (classic RAG over OIG guidance, with citations and links). A deterministic checker verifies every number against the facts and every citation against its passage; unsupported sentences are removed and logged. Label briefs "AI-generated, verified against data". Runs as a background job.
- Evaluation (docs/ai_eval.md): ~50 "ask" questions with independently computed answers (exact-match rate, latency, cost); schema retrieval recall@5 on ~30 questions; guidance retrieval recall@5 on ~30 cases; brief checks on 30 providers, with planted wrong numbers and wrong citations to prove the checker catches them.
- Tests use a fake LLM. Without an API key, AI features are hidden and the rest of the app works.

## Quality

- pytest: ingestion manifest and idempotency, NPI matching, label window and no-leakage, feature calculations on fixtures, API routes, job queue (retries, locking), agent SQL safety (rejects writes and non-allow-listed tables).
- CI: lint, type-check, tests, dbt tests on a small fixture dataset with the dbt-duckdb profile (no Snowflake, AWS or real downloads in CI), terraform fmt and terraform validate, Vitest, Playwright smoke test, Docker image builds.
- CD (GitHub Actions, OIDC): on merge to main, build and push images to ECR, update App Runner, the worker service and the pipeline task definition, and upload the web build to S3 + invalidate CloudFront.
- Docs: README (architecture diagram in Mermaid, how to run locally and deploy, results, honest limitations), RUNBOOK.md (how to rerun a failed month, rotate keys, tear down/bring up the app), COSTS.md (measured AWS + Snowflake costs per month).
- .gitignore: data/, mlruns/, .env, *.p8, *.pem, *.parquet, *.csv, *.zip, .terraform/, .tfstate, node_modules, dist, dbt target/ and logs/.

## Later (DO NOT BUILD NOW): describe in docs/ROADMAP.md

- Provider graph: links from shared addresses/organizations (full NPPES file) and referral links (CMS medical equipment data), computed with SQL + NetworkX, stored as tables. Graph features (measured with/without), a network panel, graph context in briefs. Discount links through very large locations (e.g. hospitals).
- Fraud tip line: a voice agent (reusing the voice stack from my claims app) that takes tips, matches the named provider to an NPI, and attaches tips to profiles. Tips are simulated and never used as labels or features.

## Milestones. STOP at each checkpoint.

- **M0:** Research the sources (official URLs, years, file sizes, record layouts, LEIE exclusion types, latest billing year with a complete 2-year label window). Estimate Snowflake credits and monthly AWS cost. Write docs/PLAN.md, infra/snowflake/setup.sql and the Terraform skeleton. STOP, and tell me exactly: how to install/configure the AWS CLI and Terraform, how to run the Snowflake setup SQL, and what to put in .env.
- **M1:** Terraform for the low-cost data foundation only (Terraform state bucket, raw S3 bucket, IAM roles, Snowflake storage integration handshake, ECR, Secrets Manager, Budgets alarm). Verify Snowflake can read from S3. Ingest the dev scope (2–3 years) → S3 → Snowflake RAW, run from my laptop via Dagster. Show row counts, S3 paths, timings, credits and AWS cost so far. STOP.
- **M2:** dbt clean layer with tests, LEIE → NPI matching, exclusion-type filter. Show match rates, 10 sample matches (including uncertain ones), and the proposed fraud-related exclusion types. STOP.
- **M3:** Features and labels. Show positives per year, base rate, no-leakage test results, and 5 example provider-years with plain-English features. STOP.
- **M4:** Load the remaining years, then models and evaluation (dev scope first, then all years). Show the results table vs. baseline, CIs, fairness, training times, credits, and the model card. STOP.
- **M5:** Batch scoring, monitoring, live check, export to Postgres (local Docker Postgres for now), Dagster schedules. Then package the pipeline as a container and add the EventBridge → Fargate scheduled task in Terraform; run it once in AWS end-to-end. STOP with the run's logs, duration and cost.
- **M6:** API + worker + job queue + investigator app (without AI features), running locally with Docker Compose. Give me Playwright screenshots. STOP.
- **M7:** AI features (RAG, Ask the data, briefs) + evaluation. STOP with the eval results.
- **M8:** Deploy the app to AWS: RDS Postgres, App Runner (API), Fargate worker service, S3 + CloudFront (web), CloudWatch alarms, CI/CD with OIDC, the app-down/app-up targets. Show me the Terraform plan and monthly cost estimate first and wait for my OK. Then finish README, RUNBOOK, COSTS, ROADMAP. STOP with a summary: what's done, live URLs, test results, known gaps, total Snowflake credits and AWS spend so far.

Small commits with clear messages, one branch per milestone. Don't push.

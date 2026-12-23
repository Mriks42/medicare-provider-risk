# Medicare Provider Risk

[![CI](https://github.com/Mriks42/medicare-provider-risk/actions/workflows/ci.yml/badge.svg)](https://github.com/Mriks42/medicare-provider-risk/actions/workflows/ci.yml)

Ranks Medicare providers by fraud risk using public US government data, so investigators can decide
where to look first. A data and ML platform on AWS and Snowflake, refreshed monthly, with an
investigator web app and AI features that are checked against the data.

> **Prioritization, not a fraud verdict.** A high score means a provider's billing pattern resembles
> that of providers who were later excluded for fraud-related reasons. It is not evidence of
> wrongdoing, and nobody should be treated as a fraudster because of a score.

**Live app:** https://d1ug7fvpl0qoiy.cloudfront.net. It's up only for demos (about $1.30 a day
while up), with provider names masked. There's no public sign-up: ask me for a demo login. The
screenshots below show the main screens.

| Risk list | Provider brief (AI, verified against data) | Ask the data |
|---|---|---|
| ![Risk list](docs/screenshots/m6/02-risk-list.png) | ![Provider brief](docs/screenshots/m7/02-provider-brief.png) | ![Ask the data](docs/screenshots/m7/01-ask-the-data.png) |

## What it does

- **Ranks** about 1.3 million provider-years per billing year (CMS Part B, 2022–2024) with a
  LightGBM model trained on which providers were later excluded by HHS-OIG for fraud-related
  reasons, and explains each score with its top reasons and peer comparisons.
- **Investigator app:** a filterable risk list, provider profiles with peer distributions, a peer
  explorer, CSV exports as background jobs, the model card, and a data health page (freshness,
  pipeline runs, dbt tests, drift, a live check against newly excluded providers, AI usage).
- **AI features** (Claude, `claude-haiku-5-5`):
  - *Ask the data*: a question becomes SQL over allow-listed read-only Snowflake views (role
    `AGENT_READER`, row limit, 30 s timeout). The app shows the answer, a table or chart, and the
    exact SQL. Every number in the answer is checked against the result rows.
  - *Provider brief*: the model gets only that provider's computed facts plus guidance passages
    retrieved from HHS-OIG fraud alerts and compliance guides (RAG over pgvector). A deterministic
    checker verifies every number and every quote; unsupported sentences are removed and logged.
  - Without an API key the AI features are hidden and everything else works.

## Architecture

```mermaid
flowchart TB
  SRC["Official sources<br/>CMS billing · HHS-OIG exclusions · NPI Registry · OIG guidance<br/>(URLs found from catalogs at run time)"]

  subgraph monthly["Monthly pipeline: EventBridge → ECS Fargate task (Dagster)"]
    direction TB
    ING["Ingest<br/>checksum manifest, idempotent"]
    LAKE[("S3 data lake<br/>raw files + serving snapshots")]
    SF[("Snowflake + dbt<br/>staging → clean → features → labels → serving")]
    ML["LightGBM scoring<br/>+ SHAP reasons"]
    ING --> LAKE
    LAKE -->|"internal stage"| SF
    SF <--> ML
    SF -->|"Parquet export"| LAKE
  end

  subgraph app["Investigator app on AWS (up for demos)"]
    direction TB
    CF["CloudFront<br/>React web app from S3"]
    GW["API Gateway HTTP API<br/>VPC Link + Cloud Map"]
    API["API · FastAPI<br/>ECS Fargate"]
    WK["Worker · exports, AI jobs<br/>ECS Fargate"]
    PG[("RDS PostgreSQL<br/>+ pgvector")]
    CF -->|"/api/*"| GW --> API --> PG
    WK --> PG
  end

  SRC --> ING
  LAKE -->|"load"| PG
  USER["Investigator"] --> CF
  WK -->|"Ask the data: read-only views"| SF
  WK --> CLAUDE["Claude API"]
```

- **Data:** every download is archived in S3 (CMS files converted to Parquet on the way in, the
  exclusion files also kept as the original CSV), with a manifest of URL, release date and the
  original's SHA-256, so reruns are idempotent. Snowflake loads them through an internal stage. dbt builds the clean layer, the
  LEIE → NPI matching, features (peer z-scores within specialty and state, trends, patient mix) and
  labels (fraud-related exclusion within 2 years after the billing year, with no-leakage tests).
- **Model:** LightGBM against a peer-outlier rule, logistic regression and Isolation Forest, tracked
  in MLflow; train 2014–2021, validate 2022, test 2023. Scores go to Snowflake and, through a
  Parquet export, to Postgres for the app.
- **App:** React 19 + Vite + Tailwind; FastAPI; a Postgres job queue with retries and locking; a
  worker for long jobs. No load balancer and no NAT gateway: API Gateway reaches the API through a
  VPC Link and Cloud Map.
- **Infrastructure:** Terraform (`infra/terraform`), one environment (`dev`), us-east-2. Everything
  hourly-billed is behind one switch (`make app-up` / `make app-down`).

## Results

**Model** (test year 2023: 1,259,128 provider-years, 62 later excluded for fraud; base rate
0.0049%). Full tables, confidence intervals and fairness by group in
[docs/MODEL_CARD.md](docs/MODEL_CARD.md) and [docs/results/](docs/results/).

| Model | PR-AUC | Recall in top 1% | Lift in top 1% |
|---|---:|---:|---:|
| Peer-outlier rule (no ML) | 0.0001 | 3.2% | 3.2× |
| Logistic regression | 0.0002 | 3.2% | 3.2× |
| **LightGBM** | **0.0010** | **22.6%** | **22.6×** |
| Isolation Forest | 0.0001 | 4.8% | 4.8× |

**Live check:** of the 55 providers newly excluded for fraud in 2025–2026 who were in the scored
population, the model had ranked 11% in its top 1%, 38% in its top 5% and 64% in its top 10%, about
11×, 8× and 6× what a random ranking would do.

**AI** ([docs/ai_eval.md](docs/ai_eval.md)):

| Measure | Result |
|---|---|
| Ask the data: exact match on 50 questions with independently computed answers | 49 of 50 |
| Guidance retrieval recall@5 (30 cases) | 100% |
| Briefs: sentences kept after the checker (30 providers) | 356 of 364 |
| Briefs: planted wrong numbers and citations caught | 1,704 of 1,704 |
| Cost | about $0.0005 per question, $0.0017 per brief |

## Run it

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker, Node 26, Terraform 1.17, AWS CLI v2.

```bash
make setup                # Python 3.12 and all dependencies from uv.lock
make test && make lint    # pytest (Postgres tests need `make pg-up`), ruff, mypy
make dbt-ci               # the dbt project on synthetic fixtures with dbt-duckdb: no cloud needed
make web-test             # typecheck, unit tests and build of the web app
```

The real pipeline needs the AWS account, Snowflake (see [infra/snowflake/setup.sql](infra/snowflake/setup.sql))
and a `.env` from [.env.example](.env.example):

```bash
make ingest-dev && make clean-dev && make features-dev && make train-all   # M1–M4
make score && make monitor && make export                                   # M5
make guidance                                                               # M7: RAG index
make stack-up             # Postgres + API + worker + web at http://localhost:8080
make create-user EMAIL=you@example.org NAME="Your Name"
```

**Deploy** (from the laptop; GitHub runs CI only, because this account blocks GitHub OIDC):

```bash
aws login --profile mpr
make app-push             # build and push the api, worker and pipeline images (arm64)
make app-secrets          # .env → Secrets Manager (never printed)
make app-up               # plan, confirm, apply: RDS, ECS services, API Gateway (billed hourly)
make app-init             # first time only: database roles, data load, demo account
make web-deploy           # web build → S3 + CloudFront
make app-down             # when done: final snapshot, then remove the billed parts
```

[docs/RUNBOOK.md](docs/RUNBOOK.md) covers rerunning a failed month, rotating keys, tearing down and
bringing back the app, and troubleshooting. [docs/COSTS.md](docs/COSTS.md) has the measured costs.

## Honest limitations

- **Labels only see caught fraud.** "Not excluded within two years" is not "did not commit fraud",
  so precision is a lower bound, and fraud that is never prosecuted is invisible.
- **Very few positives** (62 in the test year), so every metric has a wide confidence interval.
- **The model partly finds "providers in trouble"**: newly excluded providers whose exclusion was not
  fraud-related (mostly license actions) also rank high.
- **Billing data lags 1–2 years** (2024 is the latest CMS year), and only Part B rendering providers
  with 11+ beneficiaries are covered.
- **Only about a quarter of fraud-related exclusions carry an NPI** in the LEIE; the rest cannot
  create labels, because name matching proved unreliable.
- **Patient-mix features and state can act as proxies** for poverty, race or region; fairness is
  reported by specialty, rurality and state, and must be re-checked with each model version.
- **AI:** Ask the data needs Snowflake (the trial ends about 2027-01-28). The checker verifies numbers
  and quotes, not reasoning. 1% of guidance passages from three 1998–1999 PDFs are scrambled by
  column layout.
- **Deployment:** the API Gateway endpoint is reachable directly (behind auth and throttling, without
  CloudFront's headers); CloudFront uses its default certificate; Playwright runs against a live
  stack, not in CI. See [docs/ROADMAP.md](docs/ROADMAP.md).

## Repository

```
pipeline/      Dagster assets and jobs, the run entry point, the container
dbt/           models (clean, features, labels, serving, agent views), tests, CI fixtures
ml/            features, training, evaluation, scoring, explanations
ai/            embeddings, RAG, Ask the data, briefs, checkers, evaluation
apps/api/      FastAPI, Alembic migrations, CLI (users, database bootstrap)
apps/worker/   job worker (exports, AI jobs)
apps/web/      React app, Vitest, Playwright
libs/common/   settings, database, storage, shared models
infra/         Terraform, Snowflake setup SQL, Docker Compose, deploy scripts
docs/          PLAN, STATUS, MODEL_CARD, ai_eval, RUNBOOK, COSTS, ROADMAP, BRIEF
```

## Data sources (official only)

- CMS Medicare Physician & Other Practitioners, by Provider (data.cms.gov)
- HHS-OIG List of Excluded Individuals/Entities (LEIE), monthly files and supplements
- CMS NPPES NPI Registry API, to match exclusions to NPIs
- HHS-OIG Special Fraud Alerts and compliance program guidance, for the cited briefs

Download URLs are discovered from each publisher's catalog at run time, never hard-coded.

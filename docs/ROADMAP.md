# Roadmap

What could come next, roughly in order of value. None of this is built. The two large features are
the ones the brief set aside ("Later: do not build now"); the rest are gaps found while building
M1–M8.

> **Prioritization, not a fraud verdict.** Every item keeps that framing: new signals change who is
> looked at first, never what anyone is accused of.

## 1. Provider graph

Fraud often runs through networks: shared addresses, shared organizations, referral chains.

- **Links:** providers at the same practice location or organization (the full NPPES file, monthly)
  and referral links from the CMS durable medical equipment data (ordering → supplying provider).
- **Weights:** discount links through very large locations (hospitals, big group practices), so a
  shared hospital address doesn't tie thousands of providers together.
- **Computed with** SQL in Snowflake plus NetworkX in the pipeline task, stored as tables
  (`provider_links`, per-provider graph features: degree, links to excluded providers, component
  size, PageRank on the referral graph).
- **Measured, not assumed:** train with and without the graph features on the same splits and keep
  them only if PR-AUC and recall at the top 1% improve, with the fairness checks of M4.
- **In the app:** a network panel on the provider profile (neighbours, which ones are excluded, the
  link type) and graph context in the briefs, checked by the same fact checker.

## 2. Fraud tip line

A voice agent that takes tips by phone, reusing the voice stack from the owner's claims app.

- The caller names a provider; the agent matches the name and location to an NPI with the NPI
  Registry API and confirms it with the caller.
- Tips attach to the provider's profile as a separate, clearly labelled section.
- **Tips are simulated** in this project, and they are **never used as labels or model features**:
  unverified accusations must not move a score.
- Investigators can mark a tip as reviewed; every action is logged.

## 3. Production hardening of the AWS app

| Gap | Next step |
|---|---|
| The API Gateway endpoint (`*.execute-api.*`) is reachable directly, bypassing CloudFront's security headers. Auth and throttling still apply. | Disable the default endpoint and give the API a custom domain, or have CloudFront add a secret header that the API requires. |
| CloudFront uses the default certificate, so its minimum TLS version stays at TLSv1. | A custom domain with an ACM certificate and the `TLSv1.2_2021` policy. |
| No WAF. | AWS WAF on CloudFront with the managed common and IP-reputation rule groups (about $6/month plus requests). |
| GitHub runs CI only; deploys run from the laptop. | GitHub OIDC deploys (the `ci` Terraform module) if the account's SCP ever allows OIDC providers. |
| Playwright runs against the live or local stack, not in CI. | A CI job that starts Postgres, loads the dbt CI fixtures with the real loader (as the `app_db` test fixture does), starts the API and web, and runs the smoke test. |
| The worker image is 2.4 GB because of PyTorch for the embedding model. | Export all-MiniLM-L6-v2 to ONNX and use onnxruntime (about 300 MB): faster starts, cheaper storage. |
| The worker runs on regular Fargate. | Fargate Spot (`worker_use_spot = true`, about 70% less) once Spot is confirmed for ARM64 tasks on this account; jobs survive interruption because the queue re-queues stale jobs. |
| Nobody is reminded to take the app down. | An EventBridge Scheduler rule that scales the services to 0 after N days of no sign-ins, or a budget action. |
| One database, single-AZ, 1 day of automated backups. | Multi-AZ and longer retention, if the app were ever used for real work. |

## 4. Data and model

- **All years in the lake (M5b, deferred by the owner on 2026-12-16).** Load 2013–2020 into RAW so
  features and training use the full history (about 3–6 Snowflake credits once, pay-as-you-go
  after the trial).
- **Snowflake after the trial (about 2027-01-28).** Either pay-as-you-go (about $1 a month for the
  pipeline), or a duckdb profile that runs dbt over the S3 Parquet lake inside the Fargate task.
  The second keeps the monthly refresh without Snowflake but turns off Ask the data.
- **Facts with years in briefs.** Give every fact its year (for example "Model reason 1 of 3 for
  2024"), so the five citation slips found in the M7 evaluation are kept instead of removed.
- **Column-aware PDF reading.** 1% of guidance passages (three 1998–1999 compliance guides printed in
  columns) are scrambled. pdfminer fixes those but broke a Q&A layout elsewhere; a reader that
  picks per page would fix both.
- **Drift-triggered retraining.** The monitoring job already measures feature drift; retrain and
  compare automatically when drift passes a threshold, with the champion kept unless the
  challenger wins on the held-out year.

## 5. Investigator workflow

- Case notes and assignment on a provider (who is looking, what they found), with an audit log.
- Saved searches and a weekly email of new high-tier providers in a region or specialty.
- Roles beyond investigator and admin (read-only reviewer), and single sign-on.

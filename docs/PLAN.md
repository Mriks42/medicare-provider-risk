# Medicare Provider Risk: plan

Research date: 2026-12-14. Every fact about a source below was checked on that date against the URL given, and those URLs are collected in [Sources](#16-sources).

> **Prioritization, not a fraud verdict.** The model ranks providers whose billing looks like that of providers who were later excluded for fraud-related reasons. A high score is a reason to look, not evidence of wrongdoing. This sentence appears on the README, the model card, the risk list and every provider profile.

## Contents

1. [Goal and guardrails](#1-goal-and-guardrails)
2. [Architecture](#2-architecture)
3. [Data sources](#3-data-sources)
4. [LEIE limitations](#4-leie-limitations)
5. [Exclusion types: which count as fraud-related](#5-exclusion-types-which-count-as-fraud-related)
6. [Labels, time windows and year split](#6-labels-time-windows-and-year-split)
7. [Features](#7-features)
8. [Modeling and evaluation](#8-modeling-and-evaluation)
9. [AWS: Free plan check and design choices](#9-aws-free-plan-check-and-design-choices)
10. [Cost estimates](#10-cost-estimates)
11. [Snowflake trial end and AWS Free plan end](#11-snowflake-trial-end-and-aws-free-plan-end)
12. [Security model](#12-security-model)
13. [Repository layout and changes from the brief](#13-repository-layout-and-changes-from-the-brief)
14. [Milestones](#14-milestones)
15. [Open decisions](#15-open-decisions)
16. [Sources](#16-sources)

## 1. Goal and guardrails

The project is a production-style data and ML platform that ranks Medicare providers by fraud risk using public US government data. It refreshes monthly and serves an investigator web app with AI-assisted briefs and question answering.

Guardrails:

- **Official data only:** data.cms.gov, oig.hhs.gov and npiregistry.cms.hhs.gov. Download URLs are discovered from catalogs at run time and never hardcoded. Every file's URL, release date and checksum is recorded.
- **The app reads only Postgres.** It keeps working when Snowflake is suspended or the trial ends.
- **Labels never leak:** features for year t use only data from year t and earlier, and tests prove it.
- **The AI never writes:** "Ask the data" runs read-only SQL over allow-listed views, and briefs are checked number by number against computed facts.

## 2. Architecture

```mermaid
flowchart LR
  subgraph SRC["Official sources"]
    CMS["data.cms.gov<br/>Physician & Other Practitioners"]
    LEIE["oig.hhs.gov<br/>LEIE monthly + supplements"]
    NPI["NPI Registry API"]
    DOCS["OIG / CMS guidance documents"]
  end

  EB["EventBridge rule<br/>monthly, after the 10th"] --> TASK["ECS Fargate task<br/>Dagster pipeline"]
  SRC --> TASK
  TASK -->|"stream to Parquet"| LAKE[("S3 lake<br/>raw/ archive, serving/, mlflow/")]
  TASK -->|"PUT to internal stage,<br/>COPY INTO RAW"| SF[("Snowflake<br/>RAW, CLEAN, FEATURES,<br/>ML, SERVING, AGENT, OPS")]
  TASK -->|"dbt build, training set,<br/>scores write-back"| SF
  TASK -->|"export serving tables<br/>as Parquet"| LAKE
  LAKE -->|"load"| PG[("RDS Postgres<br/>serving tables, job queue, pgvector")]

  USER["Investigator browser"] --> CF["CloudFront"]
  CF --> WEB["S3 web bucket<br/>React build"]
  CF -->|"/api/*"| APIGW["API Gateway HTTP API"]
  APIGW -->|"VPC Link + Cloud Map"| API["ECS Fargate service<br/>FastAPI"]
  API --> PG
  WORKER["ECS Fargate service<br/>job worker"] --> PG
  WORKER -->|"Ask the data<br/>AGENT_READER, 30 s"| SF
  WORKER --> CLAUDE["Claude API"]

  SM["Secrets Manager"] -.-> TASK
  SM -.-> API
  SM -.-> WORKER
  CW["CloudWatch logs + alarms"] -.-> TASK
  CW -.-> API
  CW -.-> WORKER
```

Monthly flow:

1. EventBridge starts the Fargate task.
2. The task downloads the government data and streams it to the S3 raw zone as Parquet.
3. The task uploads each new Parquet file from S3 into a Snowflake internal stage, runs `COPY INTO` RAW (row counts checked), then removes the staged copy. Snowflake can't read the bucket directly on this AWS account; see "Snowflake and S3" in section 9.
4. dbt builds the clean, features and labels layers.
5. The pipeline scores every provider-year after the champion's training years (skipped when neither the model nor the features changed), and records drift and the live check. Retraining is not automatic: when a newer label year becomes observable, the data health page says "retraining due", and a reviewed laptop run registers and promotes the new model (M5 decision).
6. Scores go to `ML.SCORES`.
7. The task exports the serving tables from Snowflake as Parquet to `s3://…/serving/` and loads them into RDS Postgres (from M8; until then, local Docker Postgres loads the same export).

Serving tables go through S3 on purpose: Postgres can be rebuilt from S3 without Snowflake.

Local development runs the same code in Docker Compose (Postgres with pgvector, API, worker, web, Dagster UI). A storage abstraction writes to `./data` locally and to S3 in AWS, and local runs use a small slice of data.

## 3. Data sources

### 3.1 CMS Medicare Physician & Other Practitioners: by Provider

Each row is one provider (NPI) in one year. The dataset is published annually, about 17 months after the data year ends.

The files are discovered from the CMS DCAT catalog (`https://data.cms.gov/data.json`) by matching the title `Medicare Physician & Other Practitioners - by Provider : <release>` and taking the CSV `downloadURL`. The URLs change with every re-release, so they are never hardcoded. Row counts come from the data API (`/data-api/v1/dataset/<id>/data/stats`), and file sizes from HTTP range requests.

| Data year | Catalog `modified` | File `Last-Modified` | Rows | CSV size | Download URL |
|---|---|---|---:|---:|---|
| 2013 | 2025-03-26 | 2025-11-07 | 956,251 | 326 MB | [MUP_PHY_R25_P05_V20_D13_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/4fe919a0-94d4-4681-b076-4106f3766eef/MUP_PHY_R25_P05_V20_D13_Prov.csv) |
| 2014 | 2025-03-26 | 2025-11-07 | 986,657 | 336 MB | [MUP_PHY_R25_P05_V20_D14_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/da4b3b2b-1ee2-4e25-b2fe-012b880afd37/MUP_PHY_R25_P05_V20_D14_Prov.csv) |
| 2015 | 2025-03-26 | 2025-11-07 | 1,019,377 | 348 MB | [MUP_PHY_R25_P05_V20_D15_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/efb7e2f9-b903-4f54-b57f-742f436c316f/MUP_PHY_R25_P05_V20_D15_Prov.csv) |
| 2016 | 2025-03-26 | 2025-11-07 | 1,053,958 | 362 MB | [MUP_PHY_R25_P05_V20_D16_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/e4cd28e1-2d05-4f33-b232-f32b5bebc153/MUP_PHY_R25_P05_V20_D16_Prov.csv) |
| 2017 | 2025-03-26 | 2025-11-07 | 1,088,687 | 434 MB | [MUP_PHY_R25_P07_V20_D17_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/b7e195ce-710d-4584-8293-787ffc38b017/MUP_PHY_R25_P07_V20_D17_Prov.csv) |
| 2018 | 2025-03-26 | 2025-11-07 | 1,121,462 | 446 MB | [MUP_PHY_R25_P07_V20_D18_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/57ea60f2-ef4b-46f2-8778-c7a50fab1737/MUP_PHY_R25_P07_V20_D18_Prov.csv) |
| 2019 | 2025-03-26 | 2025-11-07 | 1,155,870 | 459 MB | [MUP_PHY_R25_P07_V20_D19_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/ac110c46-3429-4f3c-9348-56f0a5312cb8/MUP_PHY_R25_P07_V20_D19_Prov.csv) |
| 2020 | 2025-03-26 | 2025-11-07 | 1,161,542 | 458 MB | [MUP_PHY_R25_P07_V20_D20_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/056e8c6b-7e39-4945-b9a4-52d0a1cbbb9a/MUP_PHY_R25_P07_V20_D20_Prov.csv) |
| 2021 | 2025-03-26 | 2025-11-07 | 1,198,754 | 473 MB | [MUP_PHY_R25_P07_V20_D21_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/fc6ea9aa-12f0-4c2f-9909-6c8e06c961cf/MUP_PHY_R25_P07_V20_D21_Prov.csv) |
| 2022 | 2025-03-26 | 2025-11-07 | 1,230,293 | 485 MB | [MUP_PHY_R25_P07_V20_D22_Prov.csv](https://data.cms.gov/sites/default/files/2025-11/adcd20c5-4534-43cd-8dfa-881ebe7bacfd/MUP_PHY_R25_P07_V20_D22_Prov.csv) |
| 2023 | 2025-09-09 | 2025-04-08 | 1,259,343 | 495 MB | [MUP_PHY_R25_P05_V20_D23_Prov.csv](https://data.cms.gov/sites/default/files/2025-04/22edfd1e-d17a-4478-ad6b-92cac2a5a3c4/MUP_PHY_R25_P05_V20_D23_Prov.csv) |
| 2024 | 2026-05-21 | 2026-05-11 | 1,296,739 | 509 MB | [MUP_PHY_R26_P05_V10_D24_Prov.csv](https://data.cms.gov/sites/default/files/2026-05/7323ba02-52e7-4a86-b2ce-ad210c25d9aa/MUP_PHY_R26_P05_V10_D24_Prov.csv) |
| **Total** | | | **13,528,933** | **5.1 GB** | |

Notes:

- **Schema change.** The 2013–2016 files have 56 columns. From 2017 on there are 81, adding 25 beneficiary chronic-condition percentages (`Bene_CC_*`). Each era has its own data dictionary:
  - [2013–2016 (PDF)](https://data.cms.gov/sites/default/files/2025-03/a218a91f-46b8-4734-9dcc-f9a8f406bb49/MUP_PHY_RY25_20250312_DD_Prvdr_2013_2016_508.pdf)
  - [2017 on](https://data.cms.gov/resources/medicare-physician-other-practitioners-by-provider-data-dictionary)

  The clean layer keeps the 56 common columns for every year and treats the `Bene_CC_*` columns as available from 2017 only.
- **Two release dates per file.** The catalog's `modified` date and the file's `Last-Modified` header disagree for most years, because CMS re-uploaded 2013–2022 in November 2025. The ingest manifest records both, plus a SHA-256 of the bytes, so a re-release is detected and stored as a new release and never overwrites an old one.
- **Key columns:**
  - `Rndrng_NPI`
  - name and credentials
  - entity code (`I` individual, `O` organization)
  - address, state, ZIP5 and RUCA (urban/rural)
  - `Rndrng_Prvdr_Type` (specialty)
  - Medicare participation
  - HCPCS code count
  - beneficiaries, services, submitted charges, allowed, paid and standardized amounts, overall and split into drug and medical
  - beneficiary demographics (age, sex, race, dual eligibility)
  - average risk score
- **Small providers are missing.** CMS suppresses small cells, so providers with very few Medicare beneficiaries are not in the file. The exact threshold is in the [methodology](https://data.cms.gov/resources/medicare-physician-other-practitioners-methodology) and gets confirmed in M1. As a result, very small practices are never scored.
- **Dev scope (M1–M3):** data years 2021, 2022 and 2023: 3.69 M rows, 1.45 GB of CSV. All years come in M4.

### 3.2 By Provider and Service (later, for richer features)

This dataset has one row per provider, HCPCS code and place of service, from 2013 to 2024. It has 9.3–10.1 M rows a year, 116.3 M rows in total, and about 3 GB of CSV a year (36.7 GB in total). The same catalog lookup applies, with titles ending in `- by Provider and Service : <release>`.

It is not loaded in the first pass. It is planned as a follow-up for service-mix features (shares of E&M levels, top-code concentration and similar), because it multiplies load time and credits by about 7.

### 3.3 OIG LEIE (List of Excluded Individuals/Entities)

| Item | Value |
|---|---|
| Full database | `https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv` (15.7 MB, 84,316 rows on 2026-12-14) |
| Record layout | [leie_record_layout.pdf](https://oig.hhs.gov/exclusions/files/leie_record_layout.pdf): 18 fields: LASTNAME, FIRSTNAME, MIDNAME, BUSNAME, GENERAL, SPECIALTY, UPIN, NPI, DOB, ADDRESS, CITY, STATE, ZIP, EXCLTYPE, EXCLDATE, REINDATE, WAIVERDATE, WVRSTATE |
| Monthly supplements | `https://oig.hhs.gov/exclusions/downloadables/<yyyy>/<yymm>excl.csv` and `<yymm>rein.csv` (new exclusions and reinstatements for one month) |
| Update timing | Posted around the 10th of each month. The file posted in month M holds actions through the end of month M−1. The current file is labelled "11-2026" and was last modified 2026-12-10. |
| Supplement retention | OIG says it "only archives monthly supplement files for the previous 12 months". The page currently lists January 2025 to November 2026, and older files return 404. |

Profile of the current file (2026-12-14):

| Measure | Value |
|---|---:|
| Rows | 84,316 (80,691 individuals, 3,625 entities) |
| Rows with an NPI | 9,116 (10.8%) |
| Individuals with an NPI | 8,361 |
| Exclusion dates | 1977-07-01 to 2026-12-20 |
| Rows dated after the file date | 142, all 2026-12-20. Exclusions take effect about 20 days after notice, so dates in the future are normal. |
| Non-zero REINDATE | 0. Reinstated people are removed, so the field is always empty in this file. |

NPIs in LEIE only become common from 2008 on, after NPIs were introduced. Even for recent years, only about 25–30% of fraud-related exclusions carry an NPI, so name matching (3.4) matters.

**What we do about it:**

- **From M1:** archive every monthly `UPDATED.csv` and both supplement files permanently in S3.
- **Immediately, in the first ingest:** download all 23 months of supplements still online, from 2025-01 to 2026-11. They will disappear.
- The reinstatement supplements recover the people reinstated since January 2025, so they can be labelled correctly.

### 3.4 NPPES NPI Registry API

The docs page at `https://npiregistry.cms.hhs.gov/api-page` is rendered with JavaScript and is not machine-readable. Its behavior was confirmed with live calls on 2026-12-14:

| Rule | Observed |
|---|---|
| Endpoint | `https://npiregistry.cms.hhs.gov/api/?version=2.1&…` |
| Search fields | `number`, `enumeration_type` (`NPI-1` individual, `NPI-2` organization), `first_name`, `last_name`, `organization_name`, `taxonomy_description`, `city`, `state`, `postal_code`, `limit`, `skip` |
| `limit` | Capped at 200 (a request for 201 returns 200) |
| State-only search | Rejected: "Field state requires additional search criteria" |
| Wildcards | Trailing `*` only, with at least 2 leading characters ("Wildcards require at least two leading characters") |
| Name matching | `last_name` also matches other or former names, so returned names must be re-checked locally |
| Rate limits | No published limit and no rate-limit headers |

**Matching plan (M2).** When an LEIE row has an NPI, use it. Otherwise search by `last_name` + `first_name` + `state` (enumeration type `NPI-1`), and score each candidate on:

- exact or fuzzy name, including the middle initial
- the same state, and the city when the address matches
- a specialty or taxonomy match against LEIE `SPECIALTY`/`GENERAL`
- uniqueness: only one candidate

Each match gets a confidence of `high`, `medium` or `low`, and only `high` matches feed labels. Requests run at no more than 2 per second (`NPI_API_QPS`), with exponential backoff and jitter on 429/5xx. Every response is cached in S3 and Snowflake and keyed by the query, so reruns cost nothing.

### 3.5 Guidance documents for RAG (official sites only)

| Collection | Count | Format | Page |
|---|---:|---|---|
| OIG Special Fraud Alerts | 14 (1994–2024) | Mostly PDF, some HTML | [oig.hhs.gov/compliance/alerts](https://oig.hhs.gov/compliance/alerts/) |
| OIG Special Advisory Bulletins | 13 + 2 Medicare bulletins (1999–2026) | PDF / HTML | same page |
| OIG other guidance (policy statements, alerts) | 34 (1992–2025) | PDF / HTML | same page |
| General Compliance Program Guidance (Nov 2023) | 1 | HTML | [oig.hhs.gov/compliance/compliance-guidance](https://oig.hhs.gov/compliance/compliance-guidance/) |
| Industry-segment guidance: Medicare Advantage ICPG (2026), Nursing Facility ICPG (2024) | 2 | HTML | same page |
| Archived segment guidance (physician practices, DME, labs, home health, hospice, ambulance and others; 1998–2008) | 14 | PDF | same page |
| Exclusion guidance (1128(b)(7) criteria, effect of exclusion) | 5 | PDF / HTML | [oig.hhs.gov/exclusions/special-advisory-bulletin-and-other-guidance](https://oig.hhs.gov/exclusions/special-advisory-bulletin-and-other-guidance/) |
| CMS MLN "Medicare Fraud & Abuse: Prevent, Detect, Report" (MLN4649244) | 1 | PDF | [cms.gov MLN booklet](https://www.cms.gov/Outreach-and-Education/Medicare-Learning-Network-MLN/MLNProducts/Downloads/Fraud-Abuse-MLN4649244-Print-Friendly.pdf) |

That is about 85 documents. The originals are stored under `raw/guidance_docs/` together with their URL and publication date. They are chunked by section, and citations link back to the original URL. Byte sizes are recorded on download in M7.

**As built (M7, 2026-12-19):** the three OIG catalog pages above list 91 documents (15 Special Fraud Alerts, 21 bulletins, 33 other guidance, 18 compliance guidance, 4 exclusion guidance; 29 MB). 87 have a text layer and give 2,906 passages of about 200 words; 4 scanned PDFs are listed but not searchable. The CMS MLN booklet was left out: no CMS catalog page links to it, and URLs come only from catalogs (STATUS.md, deviation 18). Embeddings: `all-MiniLM-L6-v2`, chosen on the retrieval evaluation (`docs/ai_eval.md`).

## 4. LEIE limitations

These go into the model card and the data health page.

1. **Only current exclusions.** People who were reinstated are removed from `UPDATED.csv`. A 2015 exclusion that was reinstated in 2022 is invisible today.
   - Older label windows therefore have fewer positives than really happened.
   - Mandatory exclusions (1128(a)) last at least 5 years and reinstatement is not automatic, so recent windows (2019 onward) are far less affected.
   - The live reinstatement file shows this happening. One November 2026 reinstatement was a 1128(a)(1) exclusion from 2013.
2. **History starts now.** We archive every monthly file from M1 on, plus the supplements still online (from January 2025). Earlier history can't be rebuilt from official sources.
3. **Only caught providers are labelled.** A negative means "not excluded within 2 years", not "did not commit fraud". Precision measured against LEIE is a lower bound.
4. **Exclusion dates are effective dates**, and some are about 20 days in the future when posted. The label uses EXCLDATE.
5. **NPI coverage is partial (10.8%)**, so name + state matching via the NPI Registry is required, and uncertain matches are left out of the labels.
6. **The billing data lags 1–2 years.** The latest CMS year is 2024, released in May 2026, so scores describe behavior that is up to two years old.

## 5. Exclusion types: which count as fraud-related

Codes come from the OIG [exclusion authorities](https://oig.hhs.gov/exclusions/authorities.asp) page, and the counts are rows in the current LEIE. This is a proposal: it is confirmed in M2 and listed in the model card.

| EXCLTYPE | Authority (OIG description) | Rows | Proposed | Why |
|---|---|---:|---|---|
| 1128a1 | Conviction of program-related crimes | 26,106 | **Fraud-related** | Crimes against Medicare/Medicaid |
| 1128a2 | Conviction relating to patient abuse or neglect | 8,134 | Not fraud | Abuse, not billing fraud |
| 1128a3 | Felony conviction relating to health care fraud | 5,886 | **Fraud-related** | Health care fraud by definition |
| 1128a4 | Felony conviction relating to controlled substance | 3,592 | Not fraud | Drug offence; different behavior pattern |
| 1128b1 | Misdemeanor health care fraud; fraud in non-health care programs | 943 | **Fraud-related** | Fraud conviction |
| 1128b2 | Obstruction of an investigation or audit | 64 | **Fraud-related** (borderline) | Usually obstruction of a fraud investigation |
| 1128b3 | Misdemeanor conviction relating to controlled substance | 329 | Not fraud | Drug offence |
| 1128b4 | License revocation, suspension or surrender | 33,467 | Not fraud | Licensing action; the cause isn't recorded |
| 1128b5 | Exclusion or suspension under another federal or state program | 954 | Not fraud (borderline) | Derivative; the cause isn't recorded |
| 1128b6 | Excessive charges, unnecessary services, substandard care | 77 | **Fraud-related** | Billing abuse |
| 1128b7 | Fraud, kickbacks and other prohibited activities | 767 | **Fraud-related** | Fraud by definition |
| 1128b8 | Entities controlled by a sanctioned individual | 1,497 | Not fraud | Derivative ownership action |
| 1128b11, b12 | Failure to supply information or grant access | 14 | Not fraud | Administrative |
| 1128b14 | Default on health education loan | 2,164 | Not fraud | Student-loan default |
| 1128b15 | Individuals controlling a sanctioned entity | 37 | Not fraud | Derivative ownership action |
| 1128b16 | False statements or misrepresentation of material fact | 2 | **Fraud-related** | Misrepresentation |
| 1128Aa | Civil monetary penalty (CMPL, §1128A) | 180 | **Fraud-related** | False or fraudulent claims |
| BRCH CIA | Breach of a Corporate Integrity Agreement | 14 | **Fraud-related** | CIAs follow fraud settlements |
| BRCH SA | Breach of a settlement agreement | 28 | **Fraud-related** | Follows fraud settlements |
| 1156 | QIO quality-of-care findings | 53 | Not fraud | Quality of care |
| 1160 | Legacy peer-review (PSRO) sanction, the predecessor of 1156. Not defined by OIG; all 8 rows are dated 1981–1983, and 1156 starts in Oct 1982 | 8 | Not fraud | Quality of care; predates every label window |

That makes 34,067 rows fraud-related under this proposal. `1128b4` is the largest class. Some license actions come from fraud, but the code can't show which, so they stay out of the label, as the brief asks.

## 6. Labels, time windows and year split

**Definition.** For provider-year *(npi, t)*: **label = 1** if the provider has a fraud-related exclusion with EXCLDATE in **[Jan 1 of t+1, Dec 31 of t+2]**, and **0** otherwise.

Rules:

- Features use **only year t and earlier**.
- **Drop** the provider-year if the provider has *any* LEIE exclusion dated **on or before Dec 31 of year t**. That covers billing at or after an exclusion.
- **Only NPIs that LEIE gives itself create positives** (owner's decision at the M2 checkpoint). The impostor test showed that even `high` NPI Registry matches are often a different person with the same name, because most excluded people without an LEIE NPI never had one. A provider-year whose only possible positive is a registry match (any confidence) is dropped from training and evaluation, but still scored.
- Provider-years whose window contains only a *non*-fraud exclusion are dropped from training and evaluation, because "0" would be misleading for them (implemented in M3; confirmed by the owner at the M3 checkpoint).
- Implemented in `dbt/models/features/provider_year_labels.sql`. M3 measured 76 / 86 / 62 positives for 2021 / 2022 / 2023, a base rate of about 0.006%, below the estimate further down.

**Observability.** The window for year t is complete when the LEIE covers up to Dec 31 of t+2, plus a one-month grace for late posting.

| LEIE file | Covers through | Latest year with a complete window |
|---|---|---|
| "11-2026", posted 2026-12-10 (current) | 2026-11-30 | **2023** (window 2024-01-01 to 2025-12-31) |
| "12-2026", posted ~2027-01-10 | 2026-12-31 | 2023 (2024 still inside the grace month) |
| "01-2027", posted ~2027-02-10 | 2027-01-31 | **2024** (window 2025–2026) |

**Year split (all years, M4):**

| Role | Data years | Note |
|---|---|---|
| Lag source only | 2013 | No prior year, so no year-over-year features. Not used for training. |
| Train | 2014–2021 | Negatives downsampled (5–10%, weighted), all positives kept |
| Validate | 2022 | Early stopping, Optuna tuning, threshold choices |
| Test | 2023 | Latest year with a complete window. Full population, never tuned on. |
| Score only | 2024 | Latest CMS year. Production scores until 2024 becomes labelable in ~February 2027. |

**Dev scope (M1–M3):** train 2021, validate 2022, test 2023. Year-over-year features for 2021 are null in dev only, because 2020 isn't loaded until M4.

**Expected positives.** These counts use the current LEIE and the fraud-related set above:

| Exclusion year | Fraud-related rows | With an NPI |
|---|---:|---:|
| 2021 | 863 | 220 |
| 2022 | 1,518 | 323 |
| 2023 | 1,260 | 356 |
| 2024 | 1,591 | 441 |
| 2025 | 1,157 | 357 |

The 2023 test window (2024–2025) holds about 2,750 fraud-related exclusions, about 800 of them with an NPI. Only those who appear in the 2023 billing file count. Many excluded people are aides, business owners or pharmacies that don't bill Part B as rendering providers.

Expect a few hundred positives among about 1.26 M provider-years, a base rate of roughly 0.02–0.05%. M3 reports the exact numbers. At that rate, lift and precision at the top of the list are the meaningful metrics.

## 7. Features

One row per provider-year, computed in dbt (portable SQL, with Snowflake-only syntax kept in macros). Each feature has a plain-English sentence template in the feature catalog, for example: `pay_per_bene_z_spec_state` → "Medicare paid {value_fmt} per beneficiary, {z:+.1f} standard deviations from {specialty} peers in {state}."

| Group | Examples |
|---|---|
| Volume | beneficiaries, services, distinct HCPCS codes |
| Payments | submitted charges, allowed, paid and standardized amounts; charge-to-allowed ratio |
| Intensity | services per beneficiary, payment per service, payment per beneficiary |
| Mix | drug versus medical share of services and payment; beneficiary mix (age, dual eligibility, risk score); chronic-condition shares (2017+) |
| Change | year-over-year change in volume and payment, from t−1 only |
| Peer comparison | z-score and percentile within specialty × state and within specialty nationally, for the main intensity and payment measures |
| Context | entity type, RUCA urban/rural, Medicare participation |

A leakage test checks that every feature for year t is computed only from rows with `year <= t`. It runs on fixtures in CI (dbt-duckdb) and on Snowflake.

## 8. Modeling and evaluation

| Item | Choice |
|---|---|
| Training set | Built in SQL inside Snowflake: all positives plus a 5–10% stratified sample of negatives, with weights. Only that set is pulled into Python. |
| Models | (1) peer-outlier rule baseline, no ML; (2) logistic regression; (3) **LightGBM (main)**; (4) Isolation Forest, unsupervised, for comparison |
| Tuning | Optuna on the validation year only |
| Evaluation | Always on the **full** test year, never downsampled |
| Metrics | Precision and recall at top 100, top 500 and top 1%; PR-AUC with a bootstrap 95% CI; lift over the base rate; every model compared with the baseline. No accuracy. |
| Explanations | SHAP top reasons, turned into plain-English sentences with templates (no LLM) |
| Fairness | Flag rate and precision by state, specialty and urban/rural |
| Tracking | MLflow with artifacts in S3; versioned model; `docs/MODEL_CARD.md` |
| Cost reporting | Training time, peak memory and Snowflake credits for each run |

## 9. AWS: Free plan check and design choices

**Region:** `us-east-2` (Ohio), the same as the Snowflake account (`AWS_US_EAST_2`). S3-to-Snowflake traffic stays in-region.

**Account type: AWS "projects" sign-up (launched September 2026).** Verified on 2026-12-14:

- The account is a *project*, owned by an AWS Builder ID. AWS assigns US projects to `us-east-2`, and AWS-managed SCPs (`RegionFloor`, `BlockOrgEscape`) block other regions and changes to the AWS organization.
- **There are no IAM users and no root credentials page.** Those need "advanced features", which can't be undone. Turning them on requires the Paid plan, stops further credit earning, and rules out a spend limit. We don't turn them on.
- **CLI, SDK and Terraform access use `aws login --profile mpr`.** The credentials are for the project's `AccountFullAccessRole`; they last 12 hours and renew automatically for up to 90 days. Terraform 1.17 with AWS provider 6.75 accepts them directly; a read-only `terraform plan` was confirmed.
- **Free plan status:** USD 100 in credits and 183 days remaining on 2026-12-14, so the Free plan ends around **2027-06-15**.
- **Spend limit:** Paid-plan projects can set one, and AWS pauses the project's resources when it's reached. Set it when upgrading (section 11).
- **GitHub Actions OIDC is blocked.** The project's AWS-managed SCP `DenyIAMRestrictedActions` denies `iam:*Provider*`, so no OIDC identity provider can be created. This is decided at M8: deploy from the laptop with `aws login`, or upgrade and turn on advanced features.

**Snowflake and S3 (verified 2026-12-14).** The project also carries an AWS-managed resource control policy, `DenyAnyoneOutsideMyOrgAndAWS`, which can't be edited. It denies `sts:*` and `s3:*` (and other services) to any principal outside the AWS organization unless it is an AWS service.

Snowflake's storage-integration IAM user is outside the organization. So even with a correct trust policy and external ID, `SYSTEM$VALIDATE_STORAGE_INTEGRATION` fails with "not authorized to perform: sts:AssumeRole". An external S3 stage can't work on this account.

**Decision (yours, 2026-12-14): stay on the Free plan and use a workaround.**
- S3 remains the permanent raw archive and the serving-export location.
- The pipeline uploads each Parquet file from S3 into a Snowflake internal stage (`MPR.RAW.LANDING_STAGE`), loads it with `COPY INTO`, then removes the staged copy.
- Serving exports are written to S3 by the pipeline, not unloaded by Snowflake.
- The storage integration, external stages and IAM role from setup.sql Part B stay in place, unused, for an upgraded account.

**Free plan terms** (AWS "Choosing a plan" page):

- New accounts get USD 100 in credits, plus up to USD 100 more for completing activities.
- The free plan ends after 6 months or when the credits run out, whichever comes first. **The account then closes automatically** unless it is upgraded to the Paid plan within 90 days, and leftover credits carry over.
- Services "that could possibly deplete your credits" (Reserved Instances, Savings Plans, some Marketplace offers) aren't available.
- "Multi-Region or cross-Region features are not supported."

**Services used and their Free plan status.** The status comes from the AWS "Sign up for AWS (new)" supported-services page:

| Service | Used for | Free plan |
|---|---|---|
| S3 | Lake, web bucket, Terraform state | Included |
| ECR | Container images | Included |
| ECS (Fargate launch type) | Pipeline task, API service, worker service | ECS included. Fargate isn't named separately, but third-party reports show Fargate working on Free plan accounts. **Verified in M5** with the first task run. |
| EventBridge (rule with an ECS target) | Monthly schedule | Included. Scheduler isn't named, so we use a classic rule. |
| RDS for PostgreSQL | Serving database | Included. Third-party reports say backup retention is capped at 1 day on the Free plan; fine for us. |
| API Gateway (HTTP API) | Public API endpoint | Included |
| Cloud Map | Service discovery for the VPC Link | Included |
| CloudFront | Web distribution | Included (Lambda@Edge isn't). New accounts sometimes need an AWS Support case to enable CloudFront. Checked in M8. |
| Secrets Manager, KMS | Secrets | Included |
| CloudWatch, CloudWatch Logs, SNS | Logs, alarms, alarm email | Included |
| AWS Budgets | Budget alarm | Included |
| IAM, STS | Roles, GitHub OIDC | Included. OIDC providers aren't mentioned separately; checked in M8. |
| VPC (S3 gateway endpoint) | Private S3 access, free | Included |
| **App Runner** | (was the API host in the brief) | **Not available.** AWS closed App Runner to new customers in 2026, and it isn't on the Free plan list. |
| IAM Identity Center, IAM users | (would be used for CLI sign-in) | **Not available without advanced features.** We use `aws login` (Builder ID), verified with the CLI and Terraform. |

**Replacing App Runner.** The API runs as an **ECS Fargate service (ARM64, 0.25 vCPU / 0.5 GB) behind an API Gateway HTTP API**, connected by a VPC Link and Cloud Map service discovery. There is no load balancer and no NAT. It costs about $11/month for the API task, against about $28/month for the ALB-based ECS Express Mode that AWS recommends as the App Runner replacement.

CloudFront serves the web build from S3 and routes `/api/*` to the HTTP API. The app is same-origin, so no CORS is needed. The CloudWatch API 5xx alarm uses API Gateway metrics.

**Networking without NAT:**

- Fargate tasks run in public subnets with public IPs. Security groups have no inbound rules, except that the API accepts traffic only from the VPC Link security group.
- An S3 gateway endpoint (free) keeps lake traffic private.
- RDS sits in private subnets and accepts connections only from the API, worker and pipeline security groups.

**ARM64 (Graviton) Fargate** costs 20% less than x86 and matches the Apple Silicon dev machine. Images are built multi-arch, or arm64-only.

## 10. Cost estimates

Unit prices for us-east-2 come from the AWS Price List API on 2026-12-14:

- Fargate ARM: $0.03238 per vCPU-hour and $0.00356 per GB-hour (x86 is $0.04048 / $0.004445)
- RDS db.t4g.micro single-AZ PostgreSQL: $0.016 per hour
- RDS gp3: $0.115 per GB-month
- public IPv4: $0.005 per hour
- HTTP API: $1.00 per million requests
- Cloud Map: $0.10 per resource-month
- Secrets Manager: $0.40 per secret-month
- ECR: $0.10 per GB-month

A month is counted as 730 hours.

### 10.1 AWS, data foundation (always on from M1)

| Item | Estimate / month |
|---|---:|
| S3 lake: about 1.5 GB by-provider Parquet + LEIE archive + docs (about 10 GB later with Provider and Service) | $0.05 – $0.25 |
| ECR: 3 repositories, lifecycle keeps the last 5 images | $0.30 – $1.00 |
| Secrets Manager: 2 pipeline secrets (Snowflake pipeline key, Snowflake agent key) | $0.80 |
| CloudWatch Logs (pipeline) | $0.10 |
| Terraform state bucket, Budgets, IAM, ECS cluster, S3 gateway endpoint | $0.00 – $0.05 |
| **Subtotal** | **about $1.50** |

### 10.2 AWS, per pipeline run (M5+)

The pipeline task uses Fargate ARM64 with 2 vCPU and 12 GB (M5: scoring 2022–2024 peaked at 6.1 GB in the container test), which costs $0.1075 per hour.

| Run | Duration (est.) | Cost |
|---|---|---:|
| Monthly refresh (LEIE + dbt + scoring check + export) | 0.5–1 h | about $0.05–0.10 |
| Full rebuild (all years reloaded) | 1–2 h | about $0.20 |

The public IP adds $0.005 per hour. Ephemeral storage stays within the free 20 GB, and inbound downloads and S3-via-gateway traffic are free. **Under $0.25 per run.**

### 10.3 AWS, always-on app (M8)

| Item | Estimate / month |
|---|---:|
| RDS db.t4g.micro, single-AZ | $11.68 |
| RDS 20 GB gp3 | $2.30 |
| RDS backups (1 day, within the free allocation) | $0.00 |
| API: Fargate ARM64, 0.25 vCPU / 0.5 GB | $7.21 |
| Worker: Fargate ARM64, 0.25 vCPU / 1 GB (Spot is about 70% less if allowed) | $8.51 |
| Public IPv4 for the API and worker tasks | $7.30 |
| Cloud Map service + Route 53 private zone | $0.60 |
| API Gateway HTTP API (low traffic) | < $0.05 |
| CloudFront (always-free tier: 1 TB, 10 M requests) | $0.00 |
| Secrets Manager: 3 app secrets (DB, JWT, Anthropic) | $1.20 |
| CloudWatch logs and alarms | $0.50 |
| **Subtotal** | **about $39 (about $33 with a Spot worker)** |

`make app-down` removes the hourly-billed items: RDS (after a final snapshot), the ECS services, the VPC Link and the API. That brings the app cost to about $0.50/month for the snapshot storage. `make app-up` restores them.

### 10.4 Snowflake credits

**Account checks (setup.sql Part A, run 2026-12-14):**

| Check | Result |
|---|---|
| Region | `AWS_US_EAST_2` |
| Edition | **Enterprise** (a data retention above 1 day was accepted) |
| `CORTEX_ENABLED_CROSS_REGION` | `ANY_REGION`. Cortex `COMPLETE` answered, so Cortex is available through cross-region inference. The project still doesn't depend on it. |
| `VECTOR` type | Works |
| Key-pair login | Both service users log in (`MPR_PIPELINE_SVC` as `PIPELINE_ROLE`, `MPR_AGENT_SVC` as `AGENT_READER`) |
| Agent user | 30-second timeout active, and creating a table is refused |

An X-Small warehouse uses 1 credit per hour, billed per second with a 60-second minimum each time it resumes. The Enterprise on-demand price is about $3 per credit; confirm it in Snowsight under Admin › Cost management.

| Activity | Credits (est.) |
|---|---:|
| Initial load, dev scope (3 years, 3.7 M rows) | 0.1 |
| Initial load, all 12 years (13.5 M rows, about 1.5 GB Parquet) | 0.3 – 0.5 |
| dbt full build (clean, features with window functions and peer statistics, labels), all years | 0.3 – 0.8 |
| Training-set extraction + score write-back + serving unload | 0.2 – 0.3 |
| **Monthly scheduled run** (incremental) | **0.3 – 0.8** |
| Development and iteration, M1–M5 (interactive queries, reruns) | 20 – 40 |
| AI evaluation, M7 (about 80 agent queries, 60-second minimum each) | 1 – 2 |
| Provider and Service, later (36.7 GB of CSV) | 3 – 6 |
| **Total through M7** | **about 25 – 50 credits ≈ $75 – $150** of the $400 trial |

Storage stays under 20 GB, which costs less than $1 a month. The resource monitor (40 credits a month, notify at 75%, suspend at 100%) is the hard ceiling.

### 10.5 Claude API (M7)

Briefs and "Ask the data" use `claude-haiku-5-5` by default. Per-call token counts and cost are logged in the job table. Exact pricing is checked in M7 and reported in `docs/COSTS.md`.

**Checked in M7 (2026-12-19):** `claude-haiku-5-5` costs $0.10 per million input tokens and $0.50 per million output tokens (thinking tokens count as output; prompts here stay far below the 100K-token threshold where the rate rises). Estimated about $0.001 per question (SQL + answer calls) and $0.002 per brief. Every call is logged in `app.llm_calls` and summed on the data health page; `docs/COSTS.md` (M8) will report measured monthly totals.

## 11. Snowflake trial end and AWS Free plan end

**The Snowflake trial ends around 2027-01-28.** About 45 days were left on 2026-12-14.

- M1–M5 should finish before then, because they use Snowflake heavily.
- After the trial, the app is unaffected because it reads only Postgres.
- For the monthly pipeline there are two options:
  - **(a)** Add a card and stay on pay-as-you-go. A monthly run costs about 0.5–1 credit, roughly $2–3 a month. **Recommended**, because it keeps the architecture as designed.
  - **(b)** Run dbt with the duckdb profile inside the Fargate task over the S3 Parquet lake, with no Snowflake. "Ask the data" is hidden in that mode.
- Raw data and serving exports stay in S3, so nothing is lost either way.

**AWS Free plan.** The data foundation costs about $1.50/month, which is negligible. The always-on app (about $39/month) would use up $100–200 of credits in 2.5–5 months, and the plan ends at 6 months regardless.

Recommendations:

1. Keep the app down (`make app-down`) except during demos.
2. **Upgrade to the Paid plan before M8,** and in the same step set a **spend limit** on the project (for example $40/month). Remaining credits carry over, the account won't close, and AWS pauses the project instead of running up a bill. Don't turn on advanced features: that removes the spend limit.
3. The AWS Budgets alarm is set to $25/month, measured without credits, so you see the real spend.

## 12. Security model

- **AWS:**
  - Least-privilege IAM role per component: pipeline task, API task, worker task, task execution, Snowflake S3 reader, GitHub deploy (OIDC).
  - No long-lived AWS keys in CI.
  - Secrets live only in Secrets Manager and are injected as ECS secrets, never as plain environment values in task definitions or Terraform outputs.
  - The RDS master password is RDS-managed (`manage_master_user_password`).
- **Snowflake:**
  - Code never uses ACCOUNTADMIN.
  - Roles: `PIPELINE_ROLE` (read/write on the project database), `APP_EXPORT` (read-only on SERVING), `AGENT_READER` (read-only on the allow-listed views in `AGENT`).
  - Two key-pair service users (`TYPE = SERVICE`, no passwords), each with `DEFAULT_SECONDARY_ROLES = ()` so roles can't silently combine.
  - The agent user and warehouse have a 30-second statement timeout. The agent also enforces a row limit and a SQL allow-list parser before anything runs.
- **Snowflake and S3:**
  - On this AWS projects account, Snowflake can't assume any role here at all (section 9), so no AWS credentials or trust are ever given to Snowflake.
  - The pipeline role moves files between S3 and Snowflake. It can't delete anything under `raw/`.
  - The storage-integration role `mpr-dev-snowflake-s3` exists for a future upgraded account: it can read `raw/` and read/write `serving/` only, and its trust is pinned to Snowflake's IAM user ARN and external ID.
- **Local:**
  - `.env`, `keys/` and `*.p8` are git-ignored.
  - The Terraform backend config and `*.tfvars` are git-ignored (the account ID and alert email stay out of git).

## 13. Repository layout and changes from the brief

```
medicare-provider-risk/
├── pipeline/            Dagster assets, schedules, sensors, definitions
├── dbt/                 models (staging, clean, features, labels, serving), tests, profiles (snowflake + duckdb), seeds (CI fixtures)
├── ml/                  train, evaluate, explain, reasons
├── ai/                  rag/, ask/, brief/, eval/
├── apps/
│   ├── api/             FastAPI + SQLAlchemy + Alembic
│   ├── worker/          job worker
│   └── web/             React + TypeScript + Vite
├── libs/common/         shared settings, storage abstraction, logging, serving-DB models   (added)
├── infra/
│   ├── terraform/       bootstrap/ (state bucket), modules/, environments/dev/
│   ├── snowflake/       setup.sql
│   └── docker-compose.yml
├── tests/
├── docs/                PLAN, MODEL_CARD, ai_eval, ROADMAP, RUNBOOK, COSTS
├── data/                git-ignored, local dev only
├── .github/workflows/
├── Makefile, pyproject.toml, uv.lock, .python-version, .env.example, README.md
```

Changes from the brief, and why:

| Change | Reason |
|---|---|
| App Runner → ECS Fargate + API Gateway HTTP API | App Runner is closed to new AWS customers and not on the Free plan. This is also the cheapest no-ALB option. |
| `libs/common/` shared package | The pipeline, API and worker share settings, the storage abstraction and the Postgres serving schema. One copy avoids drift. |
| One uv workspace with a single `uv.lock` (members: pipeline, ml, ai, apps/api, apps/worker, libs/common) | Each Docker image installs only its own member's dependencies (`uv sync --package … --frozen`), so the API image stays small. |
| Python 3.12 pinned with uv | The machine has 3.14, which dbt, Dagster and torch wheels may not support yet. 3.12 meets the "3.11+" requirement. |
| Two Snowflake service users and two warehouses (pipeline and agent) | `STATEMENT_TIMEOUT_IN_SECONDS` can be set on a user or warehouse but not on a role. A separate agent identity is least privilege and gives "Ask the data" its own credit line. |
| Extra Snowflake schemas `AGENT` and `OPS` | `AGENT` holds only the allow-listed views, so `AGENT_READER` gets one schema. `OPS` holds the ingest manifest, run log, credits, dbt test results, drift and live-check history. |
| Snowflake loads through an internal stage, not the S3 external stage | The AWS projects account's managed RCP blocks Snowflake's IAM user (section 9). S3 is still the archive, and the pipeline moves each file into Snowflake. |
| `setup.sql` in two parts | The storage integration needs the IAM role ARN, and the role's trust policy needs values from the integration. Part B runs after the M1 Terraform apply. |
| `infra/terraform/bootstrap/` | The S3 backend can't create its own bucket. Bootstrap uses local state once. Locking uses S3's native `use_lockfile`, so no DynamoDB table is needed. |
| Terraform module `ci` (GitHub OIDC provider + deploy role) | It doesn't fit the other seven modules. |
| `make app-down` / `app-up` via an `app_enabled` variable | Hourly resources inside the `database` and `app` modules are gated by `count`. Secrets, roles, ECR and the lake stay, so bringing the app back is fast. |
| Serving export goes Snowflake → S3 Parquet → Postgres | Postgres can be rebuilt after `app-down`, or after the Snowflake trial, without Snowflake. |

## 14. Milestones

Each milestone gets its own branch and small commits, and nothing is pushed. **I stop at every checkpoint.**

| Milestone | Scope | Target |
|---|---|---|
| M0 | Research, this plan, `setup.sql`, Terraform skeleton | 2026-12-14 |
| M1 | Terraform data foundation (state bucket, lake, IAM, storage-integration handshake, ECR, Secrets Manager, Budgets); dev-scope ingest (2021–2023 + LEIE + supplements) to S3 and Snowflake RAW from the laptop via Dagster | Week of 2026-12-21 |
| M2 | dbt clean layer + tests, LEIE→NPI matching, exclusion-type filter | Late Dec 2026 |
| M3 | Features and labels, no-leakage tests | Early Jan 2027 |
| M4 | All years, models, evaluation, model card | Mid Jan 2027 |
| M5 | Scoring, monitoring, live check, export to Postgres, schedules, container + EventBridge → Fargate, one AWS run | Before 2027-01-28 (trial end) |
| M6 | API + worker + job queue + investigator app, locally with Docker Compose | Feb 2027 |
| M7 | AI features (RAG, Ask the data, briefs) + evaluation | Feb 2027 |
| M8 | Deploy the app to AWS (after a plan + cost review and your OK), CI/CD with OIDC, docs | Mar 2027 |

## 15. Open decisions

1. **Exclusion-type split** (section 5). Implemented in M2 as `dbt/seeds/exclusion_types.csv`, waiting for the owner's confirmation at the M2 checkpoint. The borderline codes are 1128b2 (included) and 1128b5 (excluded). 1128Aa, BRCH CIA, BRCH SA and 1160 are not defined on the OIG authorities page or in the record layout; their meaning is inferred and marked so in the seed.
2. **Budget values:** AWS $25/month; Snowflake monitor 40 credits/month.
3. **AWS Paid plan and advanced features (M8):** GitHub OIDC is blocked on this projects account. The choice is between deploying from the laptop with `aws login` on the Free or Paid plan, or upgrading and turning on advanced features, which is irreversible, removes spend limits, and would also allow the S3 external stage.
4. **After the Snowflake trial:** pay-as-you-go (recommended) or the duckdb fallback for monthly runs.
5. **Provider and Service dataset:** decided 2026-12-15: left for later, as an optional M5b after the production pipeline. It is loaded through the Fargate pipeline rather than the laptop, before the Snowflake trial ends (~2027-01-28), and is measured against the M4 model. It roughly multiplies load cost by 7, and it is the most promising source of new signal (service mix, upcoding, code concentration).

## 16. Sources

All checked 2026-12-14.

- CMS DCAT catalog: https://data.cms.gov/data.json
- CMS by-Provider landing page: https://data.cms.gov/provider-summary-by-type-of-service/medicare-physician-other-practitioners/medicare-physician-other-practitioners-by-provider
- CMS data dictionary (2017+): https://data.cms.gov/resources/medicare-physician-other-practitioners-by-provider-data-dictionary
- CMS methodology: https://data.cms.gov/resources/medicare-physician-other-practitioners-methodology
- CMS data API stats (example, 2024): https://data.cms.gov/data-api/v1/dataset/8889d81e-2ee7-448f-8713-f071038289b5/data/stats
- OIG LEIE downloads: https://oig.hhs.gov/exclusions/exclusions_list.asp
- OIG LEIE database file: https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv
- OIG LEIE record layout: https://oig.hhs.gov/exclusions/files/leie_record_layout.pdf
- OIG LEIE supplement example: https://oig.hhs.gov/exclusions/downloadables/2026/2611rein.csv
- OIG exclusion authorities: https://oig.hhs.gov/exclusions/authorities.asp
- NPI Registry API: https://npiregistry.cms.hhs.gov/api/?version=2.1&number=1972902351
- OIG alerts and bulletins: https://oig.hhs.gov/compliance/alerts/
- OIG compliance guidance: https://oig.hhs.gov/compliance/compliance-guidance/
- OIG exclusion guidance: https://oig.hhs.gov/exclusions/special-advisory-bulletin-and-other-guidance/
- CMS MLN fraud and abuse booklet: https://www.cms.gov/Outreach-and-Education/Medicare-Learning-Network-MLN/MLNProducts/Downloads/Fraud-Abuse-MLN4649244-Print-Friendly.pdf
- AWS Free plan terms: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html
- AWS Free plan services: https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html
- App Runner availability change: https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html
- ECS Express Mode: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-overview.html
- AWS Price List API (us-east-2): https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/us-east-2/index.json (and AmazonRDS, AmazonVPC, AWSSecretsManager, AmazonApiGateway, AWSCloudMap, AmazonECR)
- AWS CLI console-credential login: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html
- Snowflake storage integration: https://docs.snowflake.com/en/user-guide/data-load-s3-config-storage-integration
- Snowflake Cortex regional availability: https://docs.snowflake.com/en/user-guide/snowflake-cortex/aisql-regional-availability
- Snowflake cross-region inference: https://docs.snowflake.com/en/user-guide/snowflake-cortex/cross-region-inference
- Snowflake CREATE USER: https://docs.snowflake.com/en/sql-reference/sql/create-user
- Snowflake VECTOR type: https://docs.snowflake.com/en/sql-reference/data-types-vector

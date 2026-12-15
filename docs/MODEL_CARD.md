# Model card: Medicare provider fraud-risk ranking

> **This model ranks Medicare providers to help investigators decide whom to review first. It is a prioritization tool, not a fraud verdict.** A high score means "billing resembles providers who were later excluded for fraud", never "this provider committed fraud".

| Item | Value |
|---|---|
| Model | LightGBM gradient-boosted trees, registered in MLflow as `mpr-fraud-risk` |
| Version | MLflow registered version 2, alias `champion` (run `6dcc622ec7074510ab08975ec546fa96`, experiment `mpr-all-2y`) |
| Trained | 2026-12-15 |
| Code | `ml/src/mpr_ml/` (training: `make train-all`), features and labels in `dbt/models/features/` |
| Results | [results/all_2y.md](results/all_2y.md) (main), [results/all_3y.md](results/all_3y.md) (3-year label sensitivity), [results/dev_2y.md](results/dev_2y.md) (dev scope) |

## Intended use

- **For:** ordering a review queue. An investigator looks at the top of the list together with the provider's billing history, peer comparisons and the plain-English reasons, then decides whether anything warrants a closer look.
- **Not for:**
  - any automated action against a provider (payment holds, exclusions, denials)
  - any public statement about a provider
  - judging providers that the model ranks low as "clean"
- **Who is scored:** every NPI in the CMS *Medicare Physician & Other Practitioners – by Provider* file for the latest year. That means individual and organizational rendering providers under Part B with 11 or more Medicare beneficiaries; CMS suppresses smaller ones.

## Data

| Source | What | Release used |
|---|---|---|
| CMS Medicare Physician & Other Practitioners – by Provider | One row per NPI per year, 2013–2024: 13,528,933 provider-years | 2013–2022 re-released 2025-03-26, 2023 on 2025-09-09, 2024 on 2026-05-21 (URLs discovered from the data.cms.gov catalog) |
| OIG LEIE | Exclusions list | `UPDATED.csv` "11-2026" (covers through 2026-11-30), plus 23 monthly supplements (2025-01 to 2026-11) |
| NPPES NPI Registry API | NPI lookup for LEIE records without an NPI | Live API; every answer cached (S3 + Snowflake) |

Every download is archived in S3 with its URL, release date and SHA-256; see `OPS.INGEST_MANIFEST`.

## Label

**Definition.** For provider-year (NPI, t):
- **label = 1** if the provider has a *fraud-related* LEIE exclusion dated between **1 January of t+1 and 31 December of t+2**.
- **label = 0** otherwise.

**Rules:**
- **Features use only year t and earlier.** They actually use only t and t−1.
- **Earlier exclusions:** provider-years with any LEIE exclusion dated on or before 31 December of t are dropped.
- **Observable windows only.** A window counts only when LEIE covers its end plus one month of grace for late posting. With the current LEIE, 2023 is the latest labelable year. 2024 is scored but not labeled until about February 2027.
- **NPI link.** Only NPIs that **LEIE itself provides** create positives.
  - The NPI Registry name matching was validated with an *impostor test*: hide the true person, and count how often the matcher still picks someone.
  - Even "high" matches are wrong roughly a third of the time for people who never had an NPI.
  - So registry matches only mark a provider-year as *uncertain*, and it is left out of training and evaluation.
- **Non-fraud exclusions.** Provider-years whose window holds only a non-fraud exclusion (e.g. a license action) are left out of training and evaluation. "0" would be misleading for them.

**Fraud-related exclusion types.** Confirmed by the owner; the full list with rationale is in `dbt/seeds/exclusion_types.csv`.

| Type | Meaning |
|---|---|
| 1128a1 | Conviction of program-related crimes |
| 1128a3 | Felony health care fraud |
| 1128b1 | Misdemeanor health care fraud; fraud in other programs |
| 1128b2 | Obstruction of an investigation (borderline, included) |
| 1128b6 | Excessive charges or unnecessary services |
| 1128b7 | Fraud, kickbacks and other prohibited activities |
| 1128b16 | False statements |
| 1128Aa | Civil monetary penalty (inferred meaning) |
| BRCH CIA | Breach of a Corporate Integrity Agreement |
| BRCH SA | Breach of a settlement agreement |

Not fraud-related:
- 1128b4 license actions, the largest class, whose cause isn't recorded
- 1128a2 patient abuse
- 1128a4 / 1128b3 controlled substances
- 1128b5 action by another program (borderline, excluded)
- 1128b14 student-loan default
- ownership and administrative codes
- 1156 / 1160 quality of care

**Positives** (provider-years used for training and evaluation; the base rate is about 0.005%–0.009%, roughly 1 in 11,000 to 1 in 20,000):

| Year | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Positives | 78 | 95 | 77 | 91 | 74 | 57 | 68 | 76 | 86 | 62 |

## Features

There are 89 features per provider-year, each with a plain-English sentence in `dbt/seeds/feature_catalog.csv`:
- **volume and payments:** beneficiaries, services, distinct codes, charges, allowed, paid, standardized
- **intensity:** per beneficiary, per service, per code, charge-to-allowed
- **mix:** drug share, age, sex, dual eligibility, risk score, 25 chronic-condition shares
- **year-over-year change from t−1**
- **peer comparisons:** z-scores on a log scale and percentiles within specialty × state and specialty nationally, plus context (specialty, state, urban/rural)

**No leakage, tested.**
- `dbt/tests/assert_features_use_only_past.sql` rebuilds the features for a year with every later year deleted and requires identical values.
- It runs on every year in CI and on 2014, 2018 and 2022 on Snowflake.
- It was checked to fail when a deliberately leaky feature was added.

## Training and evaluation

**Split by year:**
- **Train:** 2014–2021, with all positives and a 10% sample of negatives weighted ×10, built in Snowflake as `ML.TRAINING_SET`.
- **Validate:** 2022, the full year. Used for Optuna tuning (30 trials) and early stopping.
- **Test:** 2023, the full year. Never used for tuning.

**Models compared:**
- peer-outlier rule (the baseline, no ML)
- logistic regression
- LightGBM (the main model)
- Isolation Forest (unsupervised)

Every metric is computed on the full test year: precision and recall at the top 100, top 500 and top 1%, PR-AUC with a 500-replicate bootstrap 95% CI, and lift over the base rate.

**Test year 2023: 1,259,128 provider-years, 62 positives, base rate 0.0049%.**

| Model | PR-AUC (95% CI) | Hits in top 100 | Hits in top 500 | Top 1%: precision (hits) | Recall at 1% | Lift at 1% |
|---|---|---:|---:|---:|---:|---:|
| Peer-outlier rule (baseline) | 0.0001 (0.0001–0.0004) | 0 | 0 | 0.02% (2 of 12,591) | 3.23% | 3.2× |
| Logistic regression | 0.0002 (0.0001–0.0007) | 0 | 1 | 0.02% (2 of 12,591) | 3.23% | 3.2× |
| **LightGBM (main)** | 0.0010 (0.0004–0.0041) | 1 | 2 | 0.11% (14 of 12,591) | 22.58% | 22.6× |
| Isolation Forest | 0.0001 (0.0001–0.0003) | 0 | 0 | 0.02% (3 of 12,591) | 4.84% | 4.8× |

Hits = provider-years in the list later excluded for fraud. Lift = precision ÷ base rate (a random list has lift 1).

**Reading these numbers:**
- **The top-1% list is the headline.** LightGBM ranks 14 of the 62 positives into it: 22.6× better than random, and 7× the peer-outlier rule (2).
- **The very top of the list is noise-level.** Hits in the top 100 and top 500 are 1–2 and unstable. A preview run on the same split, before the older years' uncertain flags were added, found 3 in the top 100 and a PR-AUC of 0.0033.
- **PR-AUC is tiny in absolute terms because the base rate is tiny.** Compare it with random (0.00005) and with the baseline, not with 1.

**Cost of training:**
- **Time:** 8.5 minutes on a 10-core laptop, of which LightGBM tuning took about 7.
- **Memory:** peak 6.6 GB.
- **Snowflake:** about 0.3 credits for all of M4, covering loading 9 more years, the full dbt build on 13.5 M rows and the training-data pulls.

## What the model learned

| Feature | Mean abs SHAP (validation sample) |
|---|---:|
| Specialty | 0.207 |
| Payment change | 0.154 |
| Standardized payment per beneficiary percentile in specialty | 0.072 |
| Dual-eligible share | 0.066 |
| State | 0.060 |
| Payment per beneficiary change | 0.040 |
| Services change | 0.031 |
| Services per beneficiary | 0.030 |
| Under-65 share | 0.022 |
| Peers in specialty and state | 0.013 |
| Beneficiaries change | 0.013 |
| Allowed amount | 0.012 |

**The strongest signal is a sudden collapse in a provider's billing.** For example: "Medicare payment was down 73% from the year before." This matches what the data shows about excluded providers: many stop billing well before the exclusion is official, typically after an arrest, an investigation or a payment suspension.

The model is therefore partly finding providers whose trouble has **already begun**. For an investigator, that is useful for confirming or prioritizing open matters. But it means the model is weaker at finding fraud that nobody has noticed yet. This is the most important caveat for interpreting its precision.

**Specialty and state matter a lot.** Exclusion rates differ by specialty and state, and the model learned those differences. See Fairness.

## Explanations

Each scored provider gets up to three reasons. These are the features with the largest positive SHAP contribution, rendered with the feature catalog sentences, so no LLM is involved. Context inputs (specialty, state, peer counts) are never shown as reasons.

In production the SHAP values come from LightGBM's own TreeSHAP (`pred_contrib`), which a test checks against the `shap` package. Of the 1,296,739 providers scored for 2024, 1,289,451 have three reasons and 16 have none (nothing raised their score).

## Scoring in production (M5)

- **What is scored:** every provider-year of every data year after the training years: 2022 (the validation year), 2023 (the test year) and 2024 (the official risk list). Training years are never scored, because their scores would look better than they are. 3,786,375 provider-years in `ML.SCORES`, in about 4 minutes.
- **Rank, percentile, tier:**
  - The rank is per data year (1 = highest risk). Tied scores share the best rank.
  - The percentile is the share of that year's providers scored at or below the provider (100 = top).
  - **high** = top 1% (12,968 providers in 2024), **elevated** = the next 4% (51,873), **low** = the rest.
  - This tiny model (10 trees) gives about 100,000 distinct scores per year, so ties are common. Tied providers share a tier, and a tier can be slightly larger than its share.
  - Only the ranking means something. The raw score is not a probability, because training downsampled and reweighted the negatives.
- **Check against M4:** re-ranking the stored 2023 scores over the evaluation population reproduces the test result exactly: 14 of 62 positives in the top 1%.
- **When it re-scores:** only when the model version, the feature values (Snowflake `HASH_AGG` per year) or the scoring code change. Monthly LEIE updates change labels, not features, so they reuse the scores. Every run is kept: `ML.SCORES` is history, not a snapshot.
- **Drift (PSI, 2024 vs 2023):** every feature is stable (largest PSI 0.018). So is the score distribution itself.

### Live check

For each monthly LEIE file, the live check takes the providers it newly excluded and asks where the model had ranked them. It uses the latest scored billing year before the exclusion; NPIs must come from LEIE itself.

- **Prospective** checks use only scores that existed before the pipeline downloaded that month's file. They are written once and never changed. The first one is the "12-2026" file (expected around 2027-01-10).
- **Retrospective** checks use the current scores. They backfill the 23 supplement months available (2025-01 to 2026-11), all scored on 2024 billing.

Retrospective result:

| Exclusions published | New fraud-related exclusions | With an LEIE NPI | Billed in 2024 (scored) | Median percentile | In top 1% | In top 5% | In top 10% |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 (12 months) | 1,256 | 385 | 32 | 93.2 | 2 | 12 | 20 |
| 2026 (11 months) | 1,079 | 310 | 23 | 92.1 | 4 | 9 | 15 |
| **Total** | **2,335** | **695** | **55** | **93.0** | **6 (11%)** | **21 (38%)** | **35 (64%)** |

- A random ranking would put 1%, 5% and 10% of them in those groups. The model's numbers are about 11×, 8× and 6× that.
- Only 55 of the 2,335 are in the scored population. Most newly excluded people are aides, owners or pharmacies, have no NPI in LEIE, or stopped billing Part B before 2024.
- Newly excluded providers whose exclusion is *not* fraud-related (mostly license actions) also rank high: 112 were scored, with a median percentile of 83.4 and 15 in the top 1%. The model partly finds "providers in trouble", as M4 already showed with billing collapses.

## Fairness

**By specialty group** (LightGBM, flagged = top 1% of the test year)

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| physician | 636,434 | 40 | 1.25% | 0.13% | 25.00% |
| practitioner | 559,807 | 19 | 0.72% | 0.05% | 10.53% |
| supplier | 62,864 | 3 | 1.05% | 0.30% | 66.67% |
| unknown | 23 | 0 | 0.00% | n/a | n/a |

**By ruca class** (LightGBM, flagged = top 1% of the test year)

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| urban | 1,117,943 | 53 | 0.99% | 0.10% | 20.75% |
| micropolitan | 90,887 | 6 | 1.04% | 0.32% | 50.00% |
| small_town | 34,063 | 2 | 1.22% | 0.00% | 0.00% |
| rural | 15,126 | 1 | 1.08% | 0.00% | 0.00% |
| unknown | 1,109 | 0 | 0.36% | 0.00% | n/a |

**By state** (LightGBM, flagged = top 1% of the test year)

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| CA | 101,957 | 6 | 1.51% | 0.13% | 33.33% |
| NY | 86,314 | 3 | 1.06% | 0.22% | 66.67% |
| TX | 83,922 | 8 | 1.36% | 0.09% | 12.50% |
| FL | 82,232 | 2 | 1.50% | 0.00% | 0.00% |
| PA | 61,913 | 2 | 0.94% | 0.00% | 0.00% |
| OH | 51,368 | 2 | 0.66% | 0.29% | 50.00% |
| IL | 50,007 | 3 | 1.28% | 0.00% | 0.00% |
| NC | 43,037 | 2 | 0.64% | 0.36% | 50.00% |
| MI | 42,936 | 4 | 1.53% | 0.30% | 50.00% |
| NJ | 38,188 | 1 | 1.37% | 0.00% | 0.00% |
| MA | 37,710 | 0 | 0.54% | 0.00% | n/a |
| GA | 35,739 | 4 | 1.22% | 0.46% | 50.00% |


How to read these tables:
- Flag rates differ by state and specialty group partly because base rates differ.
- Precision within a group rests on very few positives (often 0–8 per group in the test year), so most group differences are **not** statistically distinguishable.
- Reviewers should not treat a state's or specialty's flag rate as evidence about its providers.

## Sensitivity: 3-year label window

Same pipeline with a 3-year window [t+1, t+3]. The latest fully observable year moves back to 2022, so: train 2014–2020 (1003 positives), validate 2021, test 2022 (1,229,949 rows, 127 positives, base rate 0.0103%).

| Model | PR-AUC (95% CI) | Hits in top 100 | Hits in top 500 | Top 1%: precision (hits) | Recall at 1% | Lift at 1% |
|---|---|---:|---:|---:|---:|---:|
| Peer-outlier rule (baseline) | 0.0003 (0.0002–0.0011) | 0 | 1 | 0.07% (8 of 12,299) | 6.30% | 6.3× |
| Logistic regression | 0.0003 (0.0002–0.0009) | 0 | 1 | 0.06% (7 of 12,299) | 5.51% | 5.5× |
| **LightGBM (main)** | 0.0044 (0.0021–0.0145) | 1 | 6 | 0.34% (42 of 12,299) | 33.07% | 33.1× |
| Isolation Forest | 0.0002 (0.0002–0.0004) | 0 | 0 | 0.05% (6 of 12,299) | 4.72% | 4.7× |

The two test years differ (2023 vs 2022), so compare lifts, not raw precision.

**What it shows:**
- With the longer window, LightGBM's top 1% holds **42 of 127** positives: 33× random and about 5× the baseline. The PR-AUC interval (0.0021–0.0145) sits clearly above both the baseline and the 2-year model's estimate.
- Partly that is simply more examples (1,003 training positives instead of 616). It is also consistent with fraud being caught years after the billing it shows up in.
- The production model keeps the brief's 2-year definition. A 3-year label is the most promising change to the label if the owner wants one: the claim becomes "excluded within three years", and the newest labelable year moves back by one.

## Limitations

1. **Only caught providers are labeled.** "0" means "not excluded for fraud within two years", not "did not commit fraud", so measured precision is a lower bound. Fraud that is never prosecuted is invisible.
2. **LEIE lists only current exclusions.** Reinstated people disappear from the list. Monthly supplements recover reinstatements only since January 2025, so older windows miss some positives.
3. **Very few positives.** 62 in the test year, so every metric has a wide confidence interval and single-year results move a lot.
4. **The 2-year window misses slow cases.** Exclusions often come years after the conduct. A 3-year window roughly doubles the positives (see the sensitivity section).
5. **Billing data lags 1–2 years.** 2024 is the latest CMS year (released May 2026), so scores describe behavior that is up to two years old.
6. **NPI coverage.** Only about a quarter of fraud-related exclusions carry an NPI in LEIE. The rest can't create labels, because name matching proved unreliable.
7. **Coverage of providers.**
   - Providers with fewer than 11 Medicare beneficiaries are suppressed by CMS and never scored.
   - Only Part B rendering providers are in the data: no DME suppliers, pharmacies, hospitals or Part D prescribers.
8. **Anesthesia units.** Anesthesia "services" are billed in time units, so services-per-beneficiary deviations are extreme for anesthesiologists and nurse anesthetists.
9. **Proxies.** Patient-mix features (dual eligibility, chronic conditions) and state can act as proxies for poverty, race or region. Fairness should be re-checked with every new model version.

## Updates

- Labels for the next year become observable each February (2024 with the "01-2027" LEIE file). The monthly run then flags **retraining due** on the data health page (`serving.data_freshness`, source `labels`).
- Retraining runs on the laptop (`make train-all`, after updating the split) and registers a new MLflow version. It becomes the champion only after review (`python -m mpr_ml.registry promote <version>`, which also uploads the tracking database for the Fargate task). The monthly run then re-scores automatically, because the model version changed.
- A new CMS billing year is loaded by the monthly run and scored with the current champion.
- Monthly runs also record the live check (see above) and feature drift.

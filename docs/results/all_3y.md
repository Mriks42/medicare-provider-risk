# Results: all scope, 3-year label window

_Prioritization for investigators, not a fraud verdict._

Train 2014–2020 (760,329 rows after downsampling negatives to 10%, 1003 positives), validate 2021 (1,198,402 rows, 158 positives), test 2022 (1,229,949 rows, 127 positives, full year). 89 features. Run 2026-12-15T12:05 UTC.

## Test year

| Model | PR-AUC (95% CI) | P@100 | P@500 | P@1% | R@1% | Lift@1% | Valid PR-AUC |
|---|---|---:|---:|---:|---:|---:|---:|
| Peer-outlier rule (baseline, no ML) | 0.0003 (0.0002–0.0011) | 0.00% (0) | 0.20% (1) | 0.07% (8 of 12,299) | 6.30% | 6.3× | 0.0004 |
| Logistic regression | 0.0003 (0.0002–0.0009) | 0.00% (0) | 0.20% (1) | 0.06% (7 of 12,299) | 5.51% | 5.5× | 0.0004 |
| LightGBM (main) | 0.0044 (0.0021–0.0145) | 1.00% (1) | 1.20% (6) | 0.34% (42 of 12,299) | 33.07% | 33.1× | 0.0159 |
| Isolation Forest (unsupervised) | 0.0002 (0.0002–0.0004) | 0.00% (0) | 0.00% (0) | 0.05% (6 of 12,299) | 4.72% | 4.7× | 0.0003 |

Base rate 0.0103% (a random list's expected precision). P@k = share of the top k later excluded for fraud (hits in brackets); R@1% = share of all positives found in the top 1%; lift = P@1% / base rate. CIs: 500 Poisson-bootstrap replicates.

## Fairness (LightGBM, flagged = top 1%)

**By specialty_group**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| physician | 630,953 | 88 | 1.38% | 0.36% | 35.23% |
| practitioner | 534,264 | 34 | 0.54% | 0.28% | 23.53% |
| supplier | 64,713 | 5 | 1.08% | 0.43% | 60.00% |
| unknown | 19 | 0 | 0.00% | n/a | n/a |

**By ruca_class**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| urban | 1,092,865 | 112 | 1.00% | 0.33% | 32.14% |
| micropolitan | 87,565 | 10 | 0.99% | 0.46% | 40.00% |
| small_town | 33,202 | 4 | 1.18% | 0.51% | 50.00% |
| rural | 14,186 | 1 | 0.90% | 0.00% | 0.00% |
| unknown | 2,131 | 0 | 0.23% | 0.00% | n/a |

**By state**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| CA | 98,751 | 15 | 1.44% | 0.49% | 46.67% |
| NY | 84,964 | 6 | 1.07% | 0.11% | 16.67% |
| TX | 81,318 | 13 | 1.67% | 0.29% | 30.77% |
| FL | 79,265 | 4 | 1.86% | 0.20% | 75.00% |
| PA | 61,086 | 4 | 1.25% | 0.00% | 0.00% |
| OH | 50,343 | 5 | 0.60% | 0.33% | 20.00% |
| IL | 48,816 | 8 | 1.59% | 0.77% | 75.00% |
| MI | 42,458 | 6 | 2.08% | 0.57% | 83.33% |
| NC | 41,867 | 6 | 0.27% | 0.89% | 16.67% |
| MA | 36,982 | 2 | 0.12% | 0.00% | 0.00% |
| NJ | 36,923 | 3 | 1.42% | 0.19% | 33.33% |
| GA | 34,826 | 5 | 1.68% | 0.17% | 20.00% |
| VA | 30,457 | 2 | 0.92% | 0.00% | 0.00% |
| TN | 28,567 | 3 | 1.06% | 0.33% | 33.33% |
| WA | 28,062 | 2 | 0.05% | 0.00% | 0.00% |

## Most important features (mean |SHAP|, validation sample)

| Feature | Mean abs SHAP |
|---|---:|
| Specialty | 0.375 |
| State | 0.274 |
| Services per beneficiary | 0.128 |
| Payment change | 0.120 |
| Services change | 0.089 |
| Dual-eligible share | 0.087 |
| Share with one of six common cancers | 0.075 |
| Payment per beneficiary change | 0.075 |
| Charge-to-allowed ratio | 0.070 |
| Standardized payment per beneficiary percentile in specialty | 0.064 |
| Beneficiary average age | 0.060 |
| Beneficiaries change | 0.059 |
| Payment per beneficiary vs specialty peers nationally (z) | 0.047 |
| Standardized payment per beneficiary vs specialty peers nationally (z) | 0.040 |
| Under-65 share | 0.036 |

## Top 10 of the test year with reasons

1. General Practice, TX (score 0.536; not excluded in the window)
   - Services were down 63% from the year before.
   - 62% of beneficiaries were also on Medicaid.
   - Medicare payment was down 79% from the year before.
2. Interventional Pain Management, TX (score 0.486; not excluded in the window)
   - 62% of beneficiaries were also on Medicaid.
   - Services were down 52% from the year before.
   - Medicare payment was down 47% from the year before.
3. Independent Diagnostic Testing Facility (IDTF), CA (score 0.473; not excluded in the window)
   - 95% of beneficiaries were also on Medicaid.
   - Services were down 80% from the year before.
   - Medicare payment was down 82% from the year before.
4. Family Practice, MI (score 0.457; not excluded in the window)
   - 71% of beneficiaries were also on Medicaid.
   - Payment per beneficiary was down 60% from the year before.
   - Medicare payment was down 68% from the year before.
5. Family Practice, MI (score 0.443; not excluded in the window)
   - 58% of beneficiaries were also on Medicaid.
   - Services were down 50% from the year before.
   - Medicare payment was down 50% from the year before.
6. Licensed Clinical Social Worker, TX (score 0.435; not excluded in the window)
   - 79% of beneficiaries were also on Medicaid.
   - Medicare payment was down 76% from the year before.
   - Services were down 76% from the year before.
7. Chiropractic, CA (score 0.395; later excluded for fraud)
   - 80% of beneficiaries were also on Medicaid.
   - Medicare payment was down 52% from the year before.
   - Services were down 49% from the year before.
8. Internal Medicine, MI (score 0.383; not excluded in the window)
   - 76% of beneficiaries were also on Medicaid.
   - Billed 150.2 services per beneficiary.
   - Medicare payment was down 50% from the year before.
9. Internal Medicine, TX (score 0.382; not excluded in the window)
   - Medicare payment was down 86% from the year before.
   - Services were down 87% from the year before.
   - 59% of beneficiaries were also on Medicaid.
10. Chiropractic, CA (score 0.337; not excluded in the window)
   - 64% of beneficiaries were also on Medicaid.
   - Payment per beneficiary was down 32% from the year before.
   - Standardized payment per beneficiary was at the 100th percentile among Chiropractic providers nationally.

## Cost and timing

- Data load 88 s; whole run 460 s; peak memory 6,678 MB.
- Fit seconds: Peer-outlier rule (baseline, no ML) 0.0, Logistic regression 28.4, LightGBM (main) 260.5, Isolation Forest (unsupervised) 14.5
- Optuna trials: 30.
- MLflow: experiment `mpr-all-3y`, run `65814cf823354b34bffd4221f20cffc9`, model `models:/m-65830c9d73c74840bf88179e3fd013f0` (registered version None).

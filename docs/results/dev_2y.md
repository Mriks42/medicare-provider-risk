# Results: dev scope, 2-year label window

_Prioritization for investigators, not a fraud verdict._

Train 2021–2021 (119,919 rows after downsampling negatives to 10%, 76 positives), validate 2022 (1,230,085 rows, 86 positives), test 2023 (1,259,128 rows, 62 positives, full year). 89 features. Run 2026-12-15T09:46 UTC.

## Test year

| Model | PR-AUC (95% CI) | P@100 | P@500 | P@1% | R@1% | Lift@1% | Valid PR-AUC |
|---|---|---:|---:|---:|---:|---:|---:|
| Peer-outlier rule (baseline, no ML) | 0.0001 (0.0001–0.0004) | 0.00% (0) | 0.00% (0) | 0.02% (2 of 12,591) | 3.23% | 3.2× | 0.0003 |
| Logistic regression | 0.0002 (0.0001–0.0005) | 0.00% (0) | 0.00% (0) | 0.06% (7 of 12,591) | 11.29% | 11.3× | 0.0005 |
| LightGBM (main) | 0.0014 (0.0001–0.0135) | 1.00% (1) | 0.20% (1) | 0.03% (4 of 12,591) | 6.45% | 6.5× | 0.0352 |
| Isolation Forest (unsupervised) | 0.0001 (0.0001–0.0002) | 0.00% (0) | 0.00% (0) | 0.02% (3 of 12,591) | 4.84% | 4.8× | 0.0002 |

Base rate 0.0049% (a random list's expected precision). P@k = share of the top k later excluded for fraud (hits in brackets); R@1% = share of all positives found in the top 1%; lift = P@1% / base rate. CIs: 500 Poisson-bootstrap replicates.

## Fairness (LightGBM, flagged = top 1%)

**By specialty_group**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| physician | 636,434 | 40 | 1.46% | 0.04% | 10.00% |
| practitioner | 559,807 | 19 | 0.53% | 0.00% | 0.00% |
| supplier | 62,864 | 3 | 0.56% | 0.00% | 0.00% |
| unknown | 23 | 0 | 0.00% | n/a | n/a |

**By ruca_class**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| urban | 1,117,943 | 53 | 0.97% | 0.04% | 7.55% |
| micropolitan | 90,887 | 6 | 1.18% | 0.00% | 0.00% |
| small_town | 34,063 | 2 | 1.44% | 0.00% | 0.00% |
| rural | 15,126 | 1 | 1.08% | 0.00% | 0.00% |
| unknown | 1,109 | 0 | 0.18% | 0.00% | n/a |

**By state**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| CA | 101,957 | 6 | 1.46% | 0.07% | 16.67% |
| NY | 86,314 | 3 | 1.62% | 0.07% | 33.33% |
| TX | 83,922 | 8 | 2.45% | 0.05% | 12.50% |
| FL | 82,232 | 2 | 0.47% | 0.00% | 0.00% |
| PA | 61,913 | 2 | 0.16% | 0.00% | 0.00% |
| OH | 51,368 | 2 | 0.99% | 0.00% | 0.00% |
| IL | 50,007 | 3 | 1.83% | 0.00% | 0.00% |
| NC | 43,037 | 2 | 1.99% | 0.00% | 0.00% |
| MI | 42,936 | 4 | 2.20% | 0.11% | 25.00% |
| NJ | 38,188 | 1 | 0.80% | 0.00% | 0.00% |
| MA | 37,710 | 0 | 0.00% | 0.00% | n/a |
| GA | 35,739 | 4 | 1.54% | 0.00% | 0.00% |
| VA | 31,658 | 1 | 1.23% | 0.00% | 0.00% |
| TN | 29,218 | 0 | 0.98% | 0.00% | n/a |
| MN | 28,585 | 1 | 0.00% | n/a | 0.00% |

## Most important features (mean |SHAP|, validation sample)

| Feature | Mean abs SHAP |
|---|---:|
| Specialty | 0.737 |
| State | 0.685 |
| Share with diabetes | 0.147 |
| Share with arthritis | 0.118 |
| Share with heart failure | 0.111 |
| Female share | 0.093 |
| Peers in specialty and state | 0.090 |
| Share with COPD | 0.087 |
| The number of beneficiaries percentile in specialty | 0.085 |
| Share with chronic kidney disease | 0.083 |
| Share with Alzheimer's or other dementia | 0.082 |
| Under-65 share | 0.077 |
| Dual-eligible share | 0.076 |
| Over-84 share | 0.072 |
| Share with high blood pressure | 0.071 |

## Top 10 of the test year with reasons

1. Family Practice, CA (score 0.557; not excluded in the window)
   - 64% of beneficiaries had diabetes.
   - The number of beneficiaries was at the 100th percentile among Family Practice providers nationally.
   - 91% of beneficiaries were also on Medicaid.
2. Family Practice, CA (score 0.263; not excluded in the window)
   - 60% of beneficiaries had diabetes.
   - 75% of beneficiaries were also on Medicaid.
   - Billed 13,105 services in 2023.
3. General Practice, CA (score 0.205; not excluded in the window)
   - 65% of beneficiaries had diabetes.
   - 90% of beneficiaries were also on Medicaid.
   - Billed 18,349 services in 2023.
4. Psychiatry, PR (score 0.158; not excluded in the window)
   - Beneficiaries were 65 years old on average.
   - The charge-to-allowed ratio was at the 2nd percentile among Psychiatry providers nationally.
   - Medicare paid $50 per service.
5. General Practice, CA (score 0.154; not excluded in the window)
   - The number of beneficiaries was at the 99th percentile among General Practice providers nationally.
   - 55% of beneficiaries had diabetes.
   - 85% of beneficiaries were also on Medicaid.
6. Family Practice, TX (score 0.149; not excluded in the window)
   - 59% of beneficiaries had diabetes.
   - 56% of beneficiaries were also on Medicaid.
   - Payment per beneficiary was 1.1 standard deviations above the average for Family Practice providers in TX.
7. Podiatry, CA (score 0.141; not excluded in the window)
   - The number of beneficiaries was at the 100th percentile among Podiatry providers nationally.
   - 83% of beneficiaries were also on Medicaid.
   - Billed 6,460 services in 2023.
8. General Practice, CA (score 0.139; not excluded in the window)
   - 75% of beneficiaries had diabetes.
   - 96% of beneficiaries were also on Medicaid.
   - 59% of beneficiaries were women.
9. General Practice, VA (score 0.132; not excluded in the window)
   - The charge-to-allowed ratio was 3.9 standard deviations above the national average for General Practice providers.
   - 22% of beneficiaries had chronic kidney disease.
   - 19% of beneficiaries had heart failure.
10. Internal Medicine, IL (score 0.127; not excluded in the window)
   - 75% of beneficiaries had diabetes.
   - 81% of beneficiaries were also on Medicaid.
   - Billed 13,115 services in 2023.

## Cost and timing

- Data load 7 s; whole run 254 s; peak memory 6,721 MB.
- Fit seconds: Peer-outlier rule (baseline, no ML) 0.0, Logistic regression 11.5, LightGBM (main) 151.8, Isolation Forest (unsupervised) 9.5
- Optuna trials: 25.
- MLflow: experiment `mpr-dev-2y`, run `df3bcd32a327460baff8e6738ed410e5`, model `models:/m-569f14a22f934d19a38492bea26cd720` (registered version 1).

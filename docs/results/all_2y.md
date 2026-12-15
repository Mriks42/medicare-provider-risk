# Results: all scope, 2-year label window

_Prioritization for investigators, not a fraud verdict._

Train 2014–2021 (879,914 rows after downsampling negatives to 10%, 616 positives), validate 2022 (1,230,085 rows, 86 positives), test 2023 (1,259,128 rows, 62 positives, full year). 89 features. Run 2026-12-15T11:57 UTC.

## Test year

| Model | PR-AUC (95% CI) | P@100 | P@500 | P@1% | R@1% | Lift@1% | Valid PR-AUC |
|---|---|---:|---:|---:|---:|---:|---:|
| Peer-outlier rule (baseline, no ML) | 0.0001 (0.0001–0.0004) | 0.00% (0) | 0.00% (0) | 0.02% (2 of 12,591) | 3.23% | 3.2× | 0.0003 |
| Logistic regression | 0.0002 (0.0001–0.0007) | 0.00% (0) | 0.20% (1) | 0.02% (2 of 12,591) | 3.23% | 3.2× | 0.0002 |
| LightGBM (main) | 0.0010 (0.0004–0.0041) | 1.00% (1) | 0.40% (2) | 0.11% (14 of 12,591) | 22.58% | 22.6× | 0.0142 |
| Isolation Forest (unsupervised) | 0.0001 (0.0001–0.0003) | 0.00% (0) | 0.00% (0) | 0.02% (3 of 12,591) | 4.84% | 4.8× | 0.0002 |

Base rate 0.0049% (a random list's expected precision). P@k = share of the top k later excluded for fraud (hits in brackets); R@1% = share of all positives found in the top 1%; lift = P@1% / base rate. CIs: 500 Poisson-bootstrap replicates.

## Fairness (LightGBM, flagged = top 1%)

**By specialty_group**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| physician | 636,434 | 40 | 1.25% | 0.13% | 25.00% |
| practitioner | 559,807 | 19 | 0.72% | 0.05% | 10.53% |
| supplier | 62,864 | 3 | 1.05% | 0.30% | 66.67% |
| unknown | 23 | 0 | 0.00% | n/a | n/a |

**By ruca_class**

| Group | Rows | Positives | Flag rate | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| urban | 1,117,943 | 53 | 0.99% | 0.10% | 20.75% |
| micropolitan | 90,887 | 6 | 1.04% | 0.32% | 50.00% |
| small_town | 34,063 | 2 | 1.22% | 0.00% | 0.00% |
| rural | 15,126 | 1 | 1.08% | 0.00% | 0.00% |
| unknown | 1,109 | 0 | 0.36% | 0.00% | n/a |

**By state**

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
| VA | 31,658 | 1 | 0.72% | 0.00% | 0.00% |
| TN | 29,218 | 0 | 0.89% | 0.00% | n/a |
| MN | 28,585 | 1 | 0.33% | 0.00% | 0.00% |

## Most important features (mean |SHAP|, validation sample)

| Feature | Mean abs SHAP |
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
| Beneficiary risk score | 0.012 |
| Services per procedure code percentile in specialty | 0.011 |
| Services per beneficiary percentile in specialty | 0.010 |

## Top 10 of the test year with reasons

1. Family Practice, MI (score 0.038; not excluded in the window)
   - Medicare payment was down 80% from the year before.
   - Payment per beneficiary was down 71% from the year before.
   - Billed 7.7 services per beneficiary.
2. Clinical Laboratory, TX (score 0.038; not excluded in the window)
   - Medicare payment was down 95% from the year before.
   - Payment per beneficiary was down 66% from the year before.
   - Billed 5.0 services per beneficiary.
3. Clinical Laboratory, MI (score 0.035; not excluded in the window)
   - Medicare payment was down 78% from the year before.
   - Payment per beneficiary was down 54% from the year before.
   - 87% of beneficiaries were also on Medicaid.
4. Internal Medicine, NJ (score 0.034; not excluded in the window)
   - Medicare payment was down 76% from the year before.
   - Payment per beneficiary was down 47% from the year before.
   - 72% of beneficiaries were also on Medicaid.
5. Interventional Pain Management, TX (score 0.033; not excluded in the window)
   - Medicare payment was down 93% from the year before.
   - Payment per beneficiary was down 88% from the year before.
   - 58% of beneficiaries were under 65 (eligible through disability).
6. Clinical Laboratory, KY (score 0.028; not excluded in the window)
   - Medicare payment was down 82% from the year before.
   - Payment per beneficiary was down 69% from the year before.
   - Billed 8.5 services per beneficiary.
7. Clinical Laboratory, LA (score 0.028; not excluded in the window)
   - Medicare payment was down 95% from the year before.
   - Payment per beneficiary was down 49% from the year before.
   - Billed 13.5 services per beneficiary.
8. Internal Medicine, MI (score 0.027; not excluded in the window)
   - Medicare payment was down 73% from the year before.
   - Billed 11.6 services per beneficiary.
   - Payment per beneficiary was down 49% from the year before.
9. Family Practice, MS (score 0.027; not excluded in the window)
   - Medicare payment was down 78% from the year before.
   - Payment per beneficiary was down 54% from the year before.
   - Billed 3.5 services per beneficiary.
10. General Practice, MI (score 0.026; not excluded in the window)
   - Medicare payment was down 93% from the year before.
   - Payment per beneficiary was down 91% from the year before.
   - 65% of beneficiaries were under 65 (eligible through disability).

## Cost and timing

- Data load 87 s; whole run 510 s; peak memory 6,587 MB.
- Fit seconds: Peer-outlier rule (baseline, no ML) 0.0, Logistic regression 35.9, LightGBM (main) 305.6, Isolation Forest (unsupervised) 15.0
- Optuna trials: 30.
- MLflow: experiment `mpr-all-2y`, run `6dcc622ec7074510ab08975ec546fa96`, model `models:/m-b263ad83ca154e3584c7face2d7896f4` (registered version 2).

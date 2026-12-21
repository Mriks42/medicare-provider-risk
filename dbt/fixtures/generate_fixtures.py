"""Write the synthetic CSV fixtures that the dbt `ci` target (dbt-duckdb) reads as RAW sources.

Every person and business here is made up. Run from the repo root after changing the cases:
    uv run python dbt/fixtures/generate_fixtures.py

The cases cover what the clean layer must handle: a re-released CMS year (keep the latest),
LEIE's 0000000000 NPI, a duplicated LEIE listing, a reinstatement that is no longer in the full
file, '0' and '00000000' as "no date", and NPI match results of each confidence level.
"""

import csv
import hashlib
from pathlib import Path

HERE = Path(__file__).parent

CMS_SOURCE_COLUMNS = [
    "Rndrng_NPI",
    "Rndrng_Prvdr_Last_Org_Name",
    "Rndrng_Prvdr_First_Name",
    "Rndrng_Prvdr_MI",
    "Rndrng_Prvdr_Crdntls",
    "Rndrng_Prvdr_Ent_Cd",
    "Rndrng_Prvdr_St1",
    "Rndrng_Prvdr_St2",
    "Rndrng_Prvdr_City",
    "Rndrng_Prvdr_State_Abrvtn",
    "Rndrng_Prvdr_State_FIPS",
    "Rndrng_Prvdr_Zip5",
    "Rndrng_Prvdr_RUCA",
    "Rndrng_Prvdr_RUCA_Desc",
    "Rndrng_Prvdr_Cntry",
    "Rndrng_Prvdr_Type",
    "Rndrng_Prvdr_Mdcr_Prtcptg_Ind",
    "Tot_HCPCS_Cds",
    "Tot_Benes",
    "Tot_Srvcs",
    "Tot_Sbmtd_Chrg",
    "Tot_Mdcr_Alowd_Amt",
    "Tot_Mdcr_Pymt_Amt",
    "Tot_Mdcr_Stdzd_Amt",
    "Drug_Sprsn_Ind",
    "Drug_Tot_HCPCS_Cds",
    "Drug_Tot_Benes",
    "Drug_Tot_Srvcs",
    "Drug_Sbmtd_Chrg",
    "Drug_Mdcr_Alowd_Amt",
    "Drug_Mdcr_Pymt_Amt",
    "Drug_Mdcr_Stdzd_Amt",
    "Med_Sprsn_Ind",
    "Med_Tot_HCPCS_Cds",
    "Med_Tot_Benes",
    "Med_Tot_Srvcs",
    "Med_Sbmtd_Chrg",
    "Med_Mdcr_Alowd_Amt",
    "Med_Mdcr_Pymt_Amt",
    "Med_Mdcr_Stdzd_Amt",
    "Bene_Avg_Age",
    "Bene_Age_LT_65_Cnt",
    "Bene_Age_65_74_Cnt",
    "Bene_Age_75_84_Cnt",
    "Bene_Age_GT_84_Cnt",
    "Bene_Feml_Cnt",
    "Bene_Male_Cnt",
    "Bene_Race_Wht_Cnt",
    "Bene_Race_Black_Cnt",
    "Bene_Race_API_Cnt",
    "Bene_Race_Hspnc_Cnt",
    "Bene_Race_NatInd_Cnt",
    "Bene_Race_Othr_Cnt",
    "Bene_Dual_Cnt",
    "Bene_Ndual_Cnt",
    "Bene_CC_BH_ADHD_OthCD_V1_Pct",
    "Bene_CC_BH_Alcohol_Drug_V1_Pct",
    "Bene_CC_BH_Tobacco_V1_Pct",
    "Bene_CC_BH_Alz_NonAlzdem_V2_Pct",
    "Bene_CC_BH_Anxiety_V1_Pct",
    "Bene_CC_BH_Bipolar_V1_Pct",
    "Bene_CC_BH_Mood_V2_Pct",
    "Bene_CC_BH_Depress_V1_Pct",
    "Bene_CC_BH_PD_V1_Pct",
    "Bene_CC_BH_PTSD_V1_Pct",
    "Bene_CC_BH_Schizo_OthPsy_V1_Pct",
    "Bene_CC_PH_Asthma_V2_Pct",
    "Bene_CC_PH_Afib_V2_Pct",
    "Bene_CC_PH_Cancer6_V2_Pct",
    "Bene_CC_PH_CKD_V2_Pct",
    "Bene_CC_PH_COPD_V2_Pct",
    "Bene_CC_PH_Diabetes_V2_Pct",
    "Bene_CC_PH_HF_NonIHD_V2_Pct",
    "Bene_CC_PH_Hyperlipidemia_V2_Pct",
    "Bene_CC_PH_Hypertension_V2_Pct",
    "Bene_CC_PH_IschemicHeart_V2_Pct",
    "Bene_CC_PH_Osteoporosis_V2_Pct",
    "Bene_CC_PH_Parkinson_V2_Pct",
    "Bene_CC_PH_Arthritis_V2_Pct",
    "Bene_CC_PH_Stroke_TIA_V2_Pct",
    "Bene_Avg_Risk_Scre",
]

LEIE_COLUMNS = [
    "LASTNAME",
    "FIRSTNAME",
    "MIDNAME",
    "BUSNAME",
    "GENERAL",
    "SPECIALTY",
    "UPIN",
    "NPI",
    "DOB",
    "ADDRESS",
    "CITY",
    "STATE",
    "ZIP",
    "EXCLTYPE",
    "EXCLDATE",
    "REINDATE",
    "WAIVERDATE",
    "WVRSTATE",
]


def raw_name(column: str) -> str:
    return column.upper()


def cms_row(npi: str, year: int, release: str, **overrides: str) -> dict[str, str]:
    row = {raw_name(c): "" for c in CMS_SOURCE_COLUMNS}
    row.update(
        {
            "RNDRNG_NPI": npi,
            "RNDRNG_PRVDR_LAST_ORG_NAME": "Example",
            "RNDRNG_PRVDR_FIRST_NAME": "Pat",
            "RNDRNG_PRVDR_ENT_CD": "I",
            "RNDRNG_PRVDR_CITY": "Springfield",
            "RNDRNG_PRVDR_STATE_ABRVTN": "IL",
            "RNDRNG_PRVDR_ZIP5": "62701",
            "RNDRNG_PRVDR_RUCA": "1",
            "RNDRNG_PRVDR_CNTRY": "US",
            "RNDRNG_PRVDR_TYPE": "Internal Medicine",
            "RNDRNG_PRVDR_MDCR_PRTCPTG_IND": "Y",
            "TOT_HCPCS_CDS": "25",
            "TOT_BENES": "180",
            "TOT_SRVCS": "950.5",
            "TOT_SBMTD_CHRG": "250000.12",
            "TOT_MDCR_ALOWD_AMT": "90000.5",
            "TOT_MDCR_PYMT_AMT": "70000.25",
            "TOT_MDCR_STDZD_AMT": "68000",
            "BENE_AVG_AGE": "73",
            "BENE_AVG_RISK_SCRE": "1.21",
        }
    )
    row.update({k.upper(): v for k, v in overrides.items()})
    row.update(
        {
            "DATA_YEAR": str(year),
            "_RELEASE": release,
            "_SOURCE_URL": "https://data.cms.gov/example.csv",
            "_FILE": f"cms_by_provider/year={year}/release={release}/data.parquet",
            "_LOADED_AT": "2026-12-14 00:00:00",
            "_RUN_ID": "fixture",
        }
    )
    return row


def leie_row(**values: str) -> dict[str, str]:
    row = dict.fromkeys(LEIE_COLUMNS, "")
    row.update({"NPI": "0000000000", "REINDATE": "00000000", "WAIVERDATE": "00000000"})
    row.update(values)
    return row


def exclusion_id(row: dict[str, str]) -> str:
    """Same as macros/leie.sql: md5 of cleaned name parts, DOB, type and date joined by '|'."""
    parts = [
        row["LASTNAME"].strip().upper(),
        row["FIRSTNAME"].strip().upper(),
        row["MIDNAME"].strip().upper(),
        row["BUSNAME"].strip().upper(),
        row["DOB"].strip(),
        row["EXCLTYPE"].strip(),
        row["EXCLDATE"].strip(),
    ]
    return hashlib.md5("|".join(parts).encode()).hexdigest()


def write(name: str, rows: list[dict[str, str]]) -> None:
    path = HERE / f"{name}.csv"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def main() -> None:
    cms = [
        cms_row("1000000001", 2021, "2025-03-26"),
        cms_row("1000000001", 2022, "2025-03-26"),
        # 2023 re-released: the older release must be dropped
        cms_row("1000000001", 2023, "2025-03-26", TOT_MDCR_PYMT_AMT="1"),
        cms_row("1000000001", 2023, "2025-09-09"),
        cms_row(
            "1000000002",
            2022,
            "2025-03-26",
            RNDRNG_PRVDR_LAST_ORG_NAME="Example Ambulance LLC",
            RNDRNG_PRVDR_FIRST_NAME="",
            RNDRNG_PRVDR_ENT_CD="O",
            RNDRNG_PRVDR_TYPE="Ambulance Service Provider",
            RNDRNG_PRVDR_STATE_ABRVTN="PR",
            RNDRNG_PRVDR_RUCA="10",
        ),
        cms_row(
            "1000000003",
            2023,
            "2025-09-09",
            RNDRNG_PRVDR_TYPE="Allergy/ Immunology",
            BENE_AGE_LT_65_CNT="",
            DRUG_SPRSN_IND="*",
            MED_SPRSN_IND="#",
        ),
        # 2024 for the same provider: its label window (2025-2026) is not complete yet
        cms_row("1000000003", 2024, "2026-05-21", RNDRNG_PRVDR_TYPE="Allergy/ Immunology"),
    ]
    # A peer group: internists in IL, 2021-2023, with one high biller (1000000015), plus:
    #   1000000004  matched by the registry to SAMPLE ALEX (fraud, 2023): uncertain, not a label
    #   1000000006  LEIE NPI, license action in 2021: prior exclusion, dropped from 2021 on
    #   1000000007  LEIE NPI, license action in 2023: only a non-fraud exclusion in the window
    peers = {
        "1000000004": (150, 600, 60000),
        "1000000006": (200, 900, 80000),
        "1000000007": (170, 700, 65000),
        "1000000010": (160, 650, 62000),
        "1000000011": (220, 1000, 90000),
        "1000000015": (240, 4800, 400000),
    }
    for npi, (benes, services, paid) in peers.items():
        for i, year in enumerate((2021, 2022, 2023)):
            growth = 1 + 0.1 * i if npi == "1000000015" else 1.0
            cms.append(
                cms_row(
                    npi,
                    year,
                    "2025-09-09" if year == 2023 else "2025-03-26",
                    TOT_BENES=str(benes),
                    TOT_SRVCS=str(round(services * growth, 1)),
                    TOT_MDCR_PYMT_AMT=str(round(paid * growth, 2)),
                    TOT_MDCR_STDZD_AMT=str(round(paid * growth * 0.97, 2)),
                    TOT_MDCR_ALOWD_AMT=str(round(paid * growth * 1.25, 2)),
                    TOT_SBMTD_CHRG=str(round(paid * growth * 3.1, 2)),
                    BENE_DUAL_CNT=str(benes // 5),
                    BENE_NDUAL_CNT=str(benes - benes // 5),
                    BENE_CC_PH_DIABETES_V2_PCT="27",
                )
            )
    write("cms_by_provider", cms)

    snapshot_meta = {
        "_RELEASE": "2026-12-10",
        "_LABEL": "11-2026",
        "_COVERS_THROUGH": "2026-11-30",
        "_SOURCE_URL": "https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv",
        "_FILE": "leie/release=2026-12-10/UPDATED.parquet",
        "_LOADED_AT": "2026-12-14 00:00:00",
        "_RUN_ID": "fixture",
    }
    fraud_no_npi = leie_row(
        LASTNAME="SAMPLE",
        FIRSTNAME="ALEX",
        MIDNAME="J",
        GENERAL="PHYSICIAN (MD, DO)",
        SPECIALTY="INTERNAL MEDICINE",
        DOB="19700101",
        CITY="SPRINGFIELD",
        STATE="IL",
        EXCLTYPE="1128a1",
        EXCLDATE="20230420",
    )
    fraud_with_npi = leie_row(
        LASTNAME="EXAMPLE",
        FIRSTNAME="PAT",
        GENERAL="PHYSICIAN (MD, DO)",
        SPECIALTY="INTERNAL MEDICINE",
        NPI="1000000001",
        DOB="19650505",
        CITY="SPRINGFIELD",
        STATE="IL",
        EXCLTYPE="1128b7",
        EXCLDATE="20240820",
    )
    license_action = leie_row(
        LASTNAME="DOE",
        FIRSTNAME="JAMIE",
        GENERAL="NURSING PROFESSION",
        SPECIALTY="NURSE/NURSES AIDE",
        DOB="19800925",
        STATE="MA",
        EXCLTYPE="1128b4",
        EXCLDATE="20260820",
    )
    duplicate_a = leie_row(
        LASTNAME="TWICE",
        FIRSTNAME="ROBIN",
        GENERAL="BUS OWNER/EXEC",
        SPECIALTY="PHARMACY",
        DOB="19690823",
        ADDRESS="P O BOX 1",
        STATE="FL",
        EXCLTYPE="1128a1",
        EXCLDATE="20221020",
    )
    duplicate_b = {**duplicate_a, "ADDRESS": "PO BOX 1"}
    entity = leie_row(
        BUSNAME="EXAMPLE MEDICAL SUPPLY INC",
        GENERAL="DME COMPANY",
        SPECIALTY="DME - GENERAL",
        STATE="TX",
        EXCLTYPE="1128b7",
        EXCLDATE="20230118",
    )
    prior_license_action = leie_row(
        LASTNAME="EARLIER",
        FIRSTNAME="MORGAN",
        GENERAL="PHYSICIAN (MD, DO)",
        SPECIALTY="INTERNAL MEDICINE",
        NPI="1000000006",
        DOB="19720202",
        STATE="IL",
        EXCLTYPE="1128b4",
        EXCLDATE="20210601",
    )
    window_license_action = leie_row(
        LASTNAME="LATER",
        FIRSTNAME="JORDAN",
        GENERAL="PHYSICIAN (MD, DO)",
        SPECIALTY="INTERNAL MEDICINE",
        NPI="1000000007",
        DOB="19740303",
        STATE="IL",
        EXCLTYPE="1128b4",
        EXCLDATE="20230315",
    )
    snapshot = [
        {**r, **snapshot_meta}
        for r in (
            fraud_no_npi,
            fraud_with_npi,
            license_action,
            duplicate_a,
            duplicate_b,
            entity,
            prior_license_action,
            window_license_action,
        )
    ]
    write("leie_snapshots", snapshot)

    reinstated = leie_row(
        LASTNAME="FORMER",
        FIRSTNAME="CASEY",
        GENERAL="IND- LIC HC SERV PRO",
        SPECIALTY="PHARMACIST",
        DOB="19750301",
        STATE="OH",
        EXCLTYPE="1128a3",
        EXCLDATE="20220620",
    )

    def supplement(row: dict[str, str], month: str, kind: str, release: str) -> dict[str, str]:
        return {
            **row,
            "_MONTH": month,
            "_KIND": kind,
            "_RELEASE": release,
            "_SOURCE_URL": f"https://oig.hhs.gov/exclusions/downloadables/{month[:4]}/x.csv",
            "_FILE": f"leie_supplements/month={month}/release={release}/{kind}.parquet",
            "_LOADED_AT": "2026-12-14 00:00:00",
            "_RUN_ID": "fixture",
        }

    supplements = [
        # New exclusion listed in a supplement, still in the full file. Uses '0' as "no date".
        supplement(
            {**fraud_no_npi, "REINDATE": "0", "WAIVERDATE": "0"}, "2025-03", "excl", "2025-04-10"
        ),
        # Reinstated in 2025-06: gone from the full file, only the supplement remembers it.
        supplement({**reinstated, "REINDATE": "20250610"}, "2025-06", "rein", "2025-07-10"),
    ]
    write("leie_supplements", supplements)

    def result(
        row: dict[str, str], npi: str, confidence: str, strategy: str, reason: str
    ) -> dict[str, str]:
        return {
            "EXCLUSION_ID": exclusion_id(row),
            "MATCHED_NPI": npi,
            "CONFIDENCE": confidence,
            "STRATEGY": strategy,
            "CANDIDATES_RETURNED": "1" if npi else "0",
            "NAME_MATCHES": "1" if npi else "0",
            "REASON": reason,
            "MATCHER_VERSION": "fixture",
            "MATCHED_AT": "2026-12-15 00:00:00",
            "RUN_ID": "fixture",
        }

    write(
        "leie_npi_match_results",
        [
            result(fraud_no_npi, "1000000004", "high", "name_state", "unique name+state, city"),
            result(reinstated, "1000000005", "medium", "name_state", "unique, no corroboration"),
            result(duplicate_a, "", "none", "name_state", "no candidates"),
        ],
    )
    write_scoring_fixtures(exclusion_id(fraud_no_npi), exclusion_id(fraud_with_npi))


def write_scoring_fixtures(excl_no_npi: str, excl_with_npi: str) -> None:
    """ML and OPS tables written by the M5 Python assets, for the serving models.

    Cases: the latest complete run wins over an older run and over a newer FAILED run (which
    even left a row behind); a model recorded twice is reported once; the live check has a
    retrospective and a prospective row; freshness keeps only each source's latest check.
    """
    reason = (
        '[{"feature":"services_per_bene_z_spec_state","contribution":0.41,'
        '"sentence":"Services per beneficiary was 3.1 standard deviations above the average '
        'for Internal Medicine providers in IL."}]'
    )
    order_2023 = ["1000000015", "1000000001", "1000000011", "1000000004", "1000000006",
                  "1000000007", "1000000010", "1000000003"]  # fmt: skip
    order_2022 = ["1000000015", "1000000011", "1000000001", "1000000004", "1000000006",
                  "1000000007", "1000000010", "1000000002"]  # fmt: skip

    def score(run: str, npi: str, year: int, rank: int, n: int, version: str) -> dict[str, str]:
        return {
            "SCORE_RUN_ID": run,
            "NPI": npi,
            "DATA_YEAR": str(year),
            "SCORE": f"{0.9 / rank:.4f}",
            "RANK": str(rank),
            "N_SCORED": str(n),
            "PERCENTILE": f"{100 * (n - rank + 1) / n:.4f}",
            "TIER": "high" if rank == 1 else "low",
            "TOP_REASON": "Services per beneficiary was high." if rank == 1 else "",
            "REASONS": reason if rank == 1 else "[]",
            "MODEL_NAME": "mpr-fraud-risk",
            "MODEL_VERSION": version,
            "SCORED_AT": "2026-12-15 10:00:00+00:00"
            if run == "run-new"
            else "2026-11-01 10:00:00+00:00",
        }

    scores = [score("run-new", npi, 2023, i + 1, 8, "2") for i, npi in enumerate(order_2023)]
    scores += [score("run-new", npi, 2022, i + 1, 8, "2") for i, npi in enumerate(order_2022)]
    scores += [score("run-old", npi, 2022, i + 1, 8, "1") for i, npi in enumerate(order_2022)]
    scores.append(score("run-failed", "1000000001", 2023, 1, 8, "3"))
    write("scores", scores)

    def run(run_id: str, status: str, version: str, finished: str, years: str) -> dict[str, str]:
        return {
            "SCORE_RUN_ID": run_id,
            "RUN_KEY": f"dagster-{run_id}",
            "MODEL_NAME": "mpr-fraud-risk",
            "MODEL_VERSION": version,
            "MODEL_RUN_ID": f"mlflow-{version}",
            "YEARS": years,
            "ROWS_SCORED": "16",
            "FINGERPRINT": f"fp-{run_id}",
            "SCORING_VERSION": "1",
            "STATUS": status,
            "STARTED_AT": finished,
            "FINISHED_AT": finished,
            "SECONDS": "12.5",
            "DETAILS": "{}",
        }

    write(
        "score_runs",
        [
            run("run-old", "complete", "1", "2026-11-01 10:05:00+00:00", "[2022]"),
            run("run-new", "complete", "2", "2026-12-15 10:05:00+00:00", "[2022, 2023]"),
            run("run-failed", "failed", "3", "2026-12-16 10:05:00+00:00", "[2023]"),
        ],
    )

    def model(version: str, recorded: str) -> dict[str, str]:
        return {
            "MODEL_NAME": "mpr-fraud-risk",
            "MODEL_VERSION": version,
            "ALIAS": "champion" if version == "2" else "",
            "MODEL_RUN_ID": f"mlflow-{version}",
            "TRAIN_YEARS": "[2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021]",
            "VALID_YEAR": "2022",
            "TEST_YEAR": "2023",
            "LABEL_WINDOW": "2",
            "N_FEATURES": "89",
            "REPORT": '{"results": {"lightgbm": {"test": {"pr_auc": 0.001}}}}',
            "RECORDED_AT": recorded,
        }

    write(
        "models",
        [
            model("1", "2026-11-01 10:00:00+00:00"),
            model("2", "2026-12-14 10:00:00+00:00"),
            model("2", "2026-12-15 10:00:00+00:00"),
        ],
    )

    def drift(run_id: str, feature: str, value: str, level: str, at: str) -> dict[str, str]:
        return {
            "SCORE_RUN_ID": run_id,
            "RUN_KEY": f"dagster-{run_id}",
            "REF_YEAR": "2022",
            "CUR_YEAR": "2023",
            "FEATURE": feature,
            "LABEL": feature.replace("_", " "),
            "PSI": value,
            "LEVEL": level,
            "REF_MEAN": "1.0",
            "CUR_MEAN": "1.1",
            "REF_MEDIAN": "1.0",
            "CUR_MEDIAN": "1.05",
            "REF_MISSING_SHARE": "0.0",
            "CUR_MISSING_SHARE": "0.0",
            "COMPUTED_AT": at,
        }

    write(
        "feature_drift",
        [
            drift("run-old", "pay_per_bene", "0.30", "major", "2026-11-01 10:05:00+00:00"),
            drift("run-new", "model_score", "0.02", "stable", "2026-12-15 10:05:00+00:00"),
            drift("run-new", "pay_per_bene", "0.12", "moderate", "2026-12-15 10:05:00+00:00"),
        ],
    )

    def fresh(source: str, status: str, at: str) -> dict[str, str]:
        return {
            "RUN_KEY": "dagster-run-new",
            "SOURCE": source,
            "DESCRIPTION": source,
            "LATEST_RELEASE": "2026-12-10",
            "COVERAGE": "fixture",
            "AGE_DAYS": "5",
            "STATUS": status,
            "DETAIL": "",
            "LAST_DOWNLOADED_AT": at,
            "LAST_LOADED_AT": at,
            "CHECKED_AT": at,
        }

    write(
        "source_freshness",
        [
            fresh("leie", "stale", "2026-11-12 09:30:00+00:00"),
            fresh("leie", "ok", "2026-12-15 10:06:00+00:00"),
            fresh("cms_by_provider", "ok", "2026-12-15 10:06:00+00:00"),
        ],
    )

    def live(kind: str, excl_id: str, npi: str, in_scored: bool, rank: str) -> dict[str, str]:
        return {
            "CHECK_KIND": kind,
            "LEIE_MONTH": "2025-03",
            "PUBLISHED_ON": "2025-04-10",
            "FIRST_DOWNLOADED_AT": "2026-12-14 05:49:00+00:00",
            "EXCLUSION_ID": excl_id,
            "NPI": npi,
            "EXCL_DATE": "2025-03-20",
            "EXCL_TYPE": "1128a1",
            "FRAUD_RELATED": "true",
            "SCORE_RUN_ID": "run-new",
            "MODEL_VERSION": "2",
            "SCORES_FINISHED_AT": "2026-12-15 10:05:00+00:00",
            "DATA_YEAR": "2023" if in_scored else "",
            "IN_SCORED_POPULATION": "true" if in_scored else "false",
            "SCORE": "0.45" if in_scored else "",
            "RANK": rank,
            "N_SCORED": "8" if in_scored else "",
            "PERCENTILE": "87.5" if in_scored else "",
            "TIER": "low" if in_scored else "",
            "RUN_KEY": "dagster-run-new",
            "CHECKED_AT": "2026-12-15 10:06:00+00:00",
        }

    write(
        "live_check_providers",
        [
            live("retrospective", excl_with_npi, "1000000001", True, "2"),
            live("retrospective", excl_no_npi, "", False, ""),
            live("prospective", excl_with_npi, "1000000001", True, "2"),
        ],
    )

    def dbt_result(run_key: str, name: str, status: str, at: str) -> dict[str, str]:
        return {
            "RUN_KEY": run_key,
            "INVOCATION_ID": f"inv-{run_key}",
            "UNIQUE_ID": f"test.mpr.{name}",
            "RESOURCE_TYPE": "test",
            "NAME": name,
            "STATUS": status,
            "FAILURES": "0",
            "ROWS_AFFECTED": "",
            "EXECUTION_SECONDS": "0.5",
            "MESSAGE": "",
            "COMPLETED_AT": at,
        }

    write(
        "dbt_results",
        [
            dbt_result(
                "dagster-run-old", "not_null_provider_year_npi", "pass", "2026-11-01 10:00:00+00:00"
            ),
            dbt_result(
                "dagster-run-new", "not_null_provider_year_npi", "pass", "2026-12-15 10:00:00+00:00"
            ),
            dbt_result(
                "dagster-run-new", "unique_provider_risk_npi", "pass", "2026-12-15 10:04:00+00:00"
            ),
        ],
    )

    def pipeline_run(run_key: str, status: str, started: str) -> dict[str, str]:
        return {
            "RUN_KEY": run_key,
            "JOB": "monthly_job",
            "ENV": "aws",
            "STATUS": status,
            "STARTED_AT": started,
            "FINISHED_AT": started,
            "SECONDS": "2400",
            "IMAGE_TAG": "abc123",
            "GIT_SHA": "abc123",
            "CREDITS_ESTIMATED": "0.4",
            "CREDITS_METERED": "",
            "FAILED_STEPS": "",
            "ERROR": "",
            "NOTE": "",
        }

    write(
        "pipeline_runs",
        [
            pipeline_run("dagster-run-old", "success", "2026-11-12 09:00:00+00:00"),
            pipeline_run("dagster-run-new", "success", "2026-12-15 09:00:00+00:00"),
        ],
    )

    write_guidance_fixtures()


# Three made-up guidance documents (real OIG titles would be confusing in a fixture), each cut into
# short passages. Vectors come from the deterministic hashing embedder: no model download in CI.
GUIDANCE_DOCS = [
    (
        "special-fraud-alerts-9001",
        "Special Fraud Alert: Laboratory Payments to Referring Physicians (fixture)",
        "special-fraud-alert",
        "2014-06-25",
        [
            "Laboratories that pay referring physicians for specimen collection, processing or "
            "packaging may violate the anti-kickback statute when the payments exceed fair market "
            "value for services actually provided.",
            "Payments to physicians that are tied to the volume of tests ordered are suspect. "
            "Physicians who accept such payments may also be liable under the anti-kickback statute.",
        ],
    ),
    (
        "compliance-guidance-9002",
        "Compliance Program Guidance for Individual and Small Group Physician Practices (fixture)",
        "compliance-guidance",
        "2000-10-05",
        [
            "Physician practices should conduct periodic audits of their coding and billing, "
            "including a review of evaluation and management services billed at the highest levels.",
            "Common risk areas include billing for services not rendered, upcoding, unbundling, and "
            "billing for medically unnecessary services.",
            "A sharp change in billing volume or in services per patient is a reason for the practice "
            "to review its claims and documentation.",
        ],
    ),
    (
        "special-advisory-bulletins-9003",
        "Updated Special Advisory Bulletin on the Effect of Exclusion (fixture)",
        "special-advisory-bulletin",
        "2013-05-08",
        [
            "No Federal health care program payment may be made for items or services furnished by "
            "an excluded person or at the direction of an excluded person.",
            "Providers should screen employees and contractors against the List of Excluded "
            "Individuals/Entities before hiring and periodically thereafter.",
        ],
    ),
]


def write_guidance_fixtures() -> None:
    from mpr_ai.embeddings import HashingEmbedder, to_pgvector

    embedder = HashingEmbedder()
    docs, chunks = [], []
    for doc_id, title, collection, published, passages in GUIDANCE_DOCS:
        docs.append(
            {
                "DOC_ID": doc_id,
                "TITLE": title,
                "COLLECTION": collection,
                "URL": f"https://oig.hhs.gov/documents/{collection}s/{doc_id[-4:]}/fixture.pdf",
                "PUBLISHED_ON": published,
                "PUBLISHED_SOURCE": "catalog",
                "CATALOG_URL": "https://oig.hhs.gov/compliance/alerts/",
                "STORAGE_URI": f"s3://example-lake/raw/guidance_docs/{doc_id}/fixture.pdf",
                "SHA256": hashlib.sha256(title.encode()).hexdigest(),
                "BYTES": "1000",
                "CONTENT_TYPE": "application/pdf",
                "PAGES": str(len(passages)),
                "CHUNKS": str(len(passages)),
                "WORDS": str(sum(len(t.split()) for t in passages)),
                "HAS_TEXT": "true",
                "EMBEDDING_MODEL": embedder.name,
                "CHUNKER_VERSION": "fixture",
                "DOWNLOADED_AT": "2026-12-19 00:00:00+00:00",
                "PROCESSED_AT": "2026-12-19 00:00:00+00:00",
                "LISTED_AT": "2026-12-19 00:00:00+00:00",
            }
        )
        vectors = embedder.embed([f"{title}\n{t}" for t in passages])
        for i, (text, vec) in enumerate(zip(passages, vectors, strict=True)):
            chunks.append(
                {
                    "CHUNK_ID": f"{doc_id}#{i:04d}",
                    "DOC_ID": doc_id,
                    "ORD": str(i),
                    "PAGE": str(i + 1),
                    "TEXT": text,
                    "N_WORDS": str(len(text.split())),
                    "EMBEDDING": to_pgvector(vec),
                    "EMBEDDING_MODEL": embedder.name,
                }
            )
    write("guidance_docs", docs)
    write("guidance_chunks", chunks)


if __name__ == "__main__":
    main()

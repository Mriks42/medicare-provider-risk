"""Print example provider-years with their label and plain-English features (M3 checkpoint).

    uv run python -m mpr_ml.show_examples          # or: make feature-examples

Picks, among provider-years used for training and evaluation: the most unusual positive, a
random positive, the most unusual negative and two random negatives. "Unusual" = largest
absolute peer z-score; random = a stable hash order, so the output is reproducible.
"""

from __future__ import annotations

from typing import Any

import snowflake.connector

from mpr_common.settings import get_settings
from mpr_ml.feature_text import describe, load_catalog, notable_peer_comparisons

EXAMPLES_SQL = """
with j as (
    select f.*, l.label, l.fraud_excl_type, l.first_fraud_excl_date,
           greatest(abs(coalesce(f.pay_per_bene_z_spec_state, 0)),
                    abs(coalesce(f.services_per_bene_z_spec_state, 0)),
                    abs(coalesce(f.payment_amount_z_spec_state, 0))) as max_z
    from MPR.FEATURES.PROVIDER_YEAR_FEATURES f
    join MPR.FEATURES.PROVIDER_YEAR_LABELS l using (npi, data_year)
    where l.in_training_eval and f.is_individual
)
(select 'Positive, most unusual' as example, * from j where label = 1 order by max_z desc limit 1)
union all
(select 'Positive, random' as example, * from j where label = 1 order by md5(npi || data_year) limit 1)
union all
(select 'Negative, most unusual' as example, * from j where label = 0
   and n_peers_spec_state >= 30 order by max_z desc limit 1)
union all
(select 'Negative, random' as example, * from j where label = 0 order by md5(npi || data_year) limit 2)
"""

PROFILE = [
    "specialty",
    "state",
    "ruca_class",
    "benes",
    "payment_amount",
    "pay_per_bene",
    "services_per_bene",
    "payment_yoy",
]


def fetch_examples() -> list[dict[str, Any]]:
    s = get_settings()
    conn = snowflake.connector.connect(
        account=s.snowflake_account,
        user=s.snowflake_pipeline_user,
        private_key_file=s.snowflake_pipeline_private_key_path,
        private_key_file_pwd=s.snowflake_pipeline_private_key_passphrase or None,
        role=s.snowflake_pipeline_role,
        warehouse=s.snowflake_pipeline_warehouse,
        database=s.snowflake_database,
        session_parameters={"QUERY_TAG": "mpr:feature-examples"},
    )
    try:
        cur = conn.cursor()
        cur.execute(EXAMPLES_SQL)
        names = [d[0].lower() for d in cur.description]
        return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    finally:
        conn.close()


def format_example(row: dict[str, Any]) -> str:
    catalog = load_catalog()
    label = (
        f"label 1: fraud-related exclusion {row['fraud_excl_type']} on {row['first_fraud_excl_date']}"
        if row["label"] == 1
        else "label 0: no fraud-related exclusion in the next two years"
    )
    lines = [f"### {row['example']}: NPI {row['npi']}, {row['data_year']} ({label})"]
    lines += [f"- {s}" for s in describe(row, catalog, PROFILE)]
    notable = notable_peer_comparisons(row, catalog)
    lines += [f"- {s}" for s in notable] or ["- No peer comparison is unusual (all |z| < 1.5)."]
    return "\n".join(lines)


def main() -> None:
    for row in fetch_examples():
        print(format_example(row))
        print()


if __name__ == "__main__":
    main()

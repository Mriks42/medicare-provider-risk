"""Agent SQL safety: only one read-only SELECT over the allow-listed AGENT views gets through."""

from __future__ import annotations

import pytest

from mpr_ai.ask.safety import UnsafeSQL, check_sql, to_dialect
from mpr_ai.ask.schema import allowed_views, load_views

ALLOWED = allowed_views()


def ok(sql: str, limit: int = 500) -> str:
    return check_sql(sql, ALLOWED, row_limit=limit).sql


def rejected(sql: str) -> str:
    with pytest.raises(UnsafeSQL) as e:
        check_sql(sql, ALLOWED, row_limit=500)
    return str(e.value)


def test_the_allow_list_is_the_agent_yml() -> None:
    assert {
        "providers", "provider_billing", "provider_risk_history", "exclusions", "exclusion_types",
        "peer_groups", "state_summary", "specialty_summary", "live_check",
    } == ALLOWED  # fmt: skip
    for view in load_views():
        assert view.description and view.columns
        assert all(c.description and c.data_type for c in view.columns), view.name


@pytest.mark.parametrize(
    "sql",
    [
        "select count(*) from AGENT.PROVIDERS where risk_tier = 'high'",
        "select state, count(*) n from providers group by state order by n desc limit 5",
        "select * from MPR.AGENT.EXCLUSIONS",
        "with t as (select npi from agent.providers where risk_tier = 'high') "
        "select count(*) from t join agent.provider_billing b using (npi)",
        "select data_year from agent.state_summary union all select data_year from agent.specialty_summary",
        "select p.npi, (select max(data_year) from agent.provider_billing) as y from agent.providers p",
        "select median(medicare_payment_usd), iff(state = 'TX', 1, 0) from agent.providers group by 2",
    ],
)
def test_allowed_queries(sql: str) -> None:
    assert ok(sql)


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("delete from agent.providers", "only SELECT"),
        ("drop view agent.providers", "only SELECT"),
        ("insert into agent.providers select * from agent.providers", "only SELECT"),
        ("update agent.providers set risk_tier = 'low'", "only SELECT"),
        ("create table agent.x as select * from agent.providers", "only SELECT"),
        ("select 1; drop table agent.providers", "exactly one statement"),
        ("select * from agent.providers; select * from agent.exclusions", "exactly one statement"),
        ("call system$wait(10)", "only SELECT"),
        ("execute immediate 'drop table x'", "only SELECT"),
        ("grant select on agent.providers to role public", "only SELECT"),
        ("show tables", "only SELECT"),
        ("select * into new_t from agent.providers", "INTO"),
        ("select * from agent.providers for update", "LOCK"),
        ("select * from MPR.SERVING.PROVIDER_RISK", "outside the AGENT"),
        ("select * from MPR.CLEAN.LEIE_EXCLUSIONS", "outside the AGENT"),
        ("select * from snowflake.account_usage.query_history", "outside the AGENT"),
        ("select * from information_schema.tables", "outside the AGENT"),
        ("select * from agent.secret_table", "not an allowed view"),
        ("select * from provider_risk", "not an allowed view"),
        ("select * from table(result_scan(last_query_id()))", "only views and subqueries"),
        ("select * from agent.providers, lateral flatten(input => top_reason)", "LATERAL"),
        ("select $1 from @mpr.raw.landing_stage", "not an allowed view"),
        ("select system$whitelist()", "AGENT view"),
        ("select system$whitelist() from agent.providers", "SYSTEM$WHITELIST"),
        ("select get_ddl('view', 'agent.providers') from agent.providers", "GET_DDL"),
        ("select current_role() from agent.providers", "CURRENT_ROLE"),
        ("select 1", "at least one AGENT view"),
        ("selec * from agent.providers", "does not parse"),
    ],
)
def test_rejected_queries(sql: str, why: str) -> None:
    assert why.lower() in rejected(sql).lower()


def test_a_cte_cannot_smuggle_another_schema() -> None:
    assert "outside" in rejected(
        "with p as (select * from mpr.serving.provider_risk) select * from p"
    )


def test_comments_do_not_hide_a_second_statement() -> None:
    assert "exactly one statement" in rejected("select 1 from agent.providers -- x\n; drop table y")


def test_the_row_limit_is_enforced() -> None:
    assert ok("select npi from agent.providers").endswith("LIMIT 500")
    assert ok("select npi from agent.providers limit 10").endswith("LIMIT 10")
    assert ok("select npi from agent.providers limit 100000").endswith("LIMIT 500")
    wrapped = ok("select state from agent.providers union select state from agent.exclusions")
    assert " ".join(wrapped.split()).startswith("SELECT * FROM (") and wrapped.endswith("LIMIT 500")
    assert ok("select npi from agent.providers", limit=7).endswith("LIMIT 7")


def test_the_checked_sql_translates_to_duckdb() -> None:
    sql = ok("select iff(risk_tier = 'high', 1, 0) as h from agent.providers")
    assert "CASE WHEN" in to_dialect(sql, "duckdb")
    assert to_dialect(sql, "snowflake") == sql

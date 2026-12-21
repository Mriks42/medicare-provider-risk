"""SQL safety for "Ask the data": only one read-only SELECT over the allow-listed AGENT views.

The SQL the LLM writes is parsed (sqlglot, Snowflake dialect) and rejected unless:
  - it is exactly one statement, and that statement is a query (SELECT / WITH / UNION ...);
  - nothing inside it writes, defines, locks or runs anything (DML, DDL, SELECT ... INTO,
    FOR UPDATE, commands such as CALL or EXECUTE IMMEDIATE);
  - every table it reads is an allow-listed view in MPR.AGENT, or a CTE it defines itself;
    FROM/JOIN sources are only named tables or subqueries (no TABLE(...), LATERAL FLATTEN, stages);
  - it calls no system or metadata function (SYSTEM$..., RESULT_SCAN, GET_DDL, ...).
Then a row limit is enforced. What runs is sqlglot's rendering of the checked tree, never the raw
text, and that rendering is what the investigator is shown.

This is one of three layers: the AGENT_READER role can only SELECT from MPR.AGENT views, and its
user and warehouse stop any statement after 30 seconds.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from mpr_ai.ask.schema import AGENT_SCHEMA

DATABASE = "MPR"
FORBIDDEN_NODES: tuple[type, ...] = (
    exp.DML,  # INSERT, UPDATE, DELETE, MERGE
    exp.DDL,  # CREATE, DROP, ALTER, ...
    exp.Command,  # anything sqlglot can't parse: CALL, EXECUTE IMMEDIATE, PUT, ...
    exp.Into,  # SELECT ... INTO
    exp.Lock,  # FOR UPDATE / FOR SHARE
    exp.Lateral,
    exp.Set,
    exp.Use,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Copy,
    exp.Grant,
    exp.Alter,
    exp.TruncateTable,
    exp.Merge,
    exp.Describe,
    exp.Show,
    exp.Pragma,
    exp.Kill,
    exp.Execute,
    exp.Analyze,
)
DENIED_FUNCTIONS = {
    "RESULT_SCAN",
    "GET_DDL",
    "LAST_QUERY_ID",
    "GENERATOR",
    "INFER_SCHEMA",
    "EXTERNAL_TABLE_FILES",
    "VALIDATE",
    "CURRENT_ACCOUNT",
    "CURRENT_USER",
    "CURRENT_ROLE",
    "CURRENT_AVAILABLE_ROLES",
    "INVOKER_ROLE",
    "IS_ROLE_IN_SESSION",
    "READ_CSV",
    "READ_PARQUET",
    "READ_JSON",
}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class UnsafeSQL(ValueError):
    """The SQL was rejected before reaching Snowflake. The message says why (sent to the LLM
    when it gets one chance to fix its query)."""


@dataclass
class CheckedSQL:
    sql: str  # what runs (normalized by sqlglot, with the enforced limit)
    views: list[str] = field(default_factory=list)
    limit: int = 0


def _statements(sql: str) -> list[Any]:
    try:
        parsed = sqlglot.parse(sql, read="snowflake")
    except ParseError as e:
        raise UnsafeSQL(f"the SQL does not parse: {str(e).splitlines()[0][:200]}") from e
    return [s for s in parsed if s is not None]


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name)
    return node.sql_name()


def check_sql(sql: str, allowed: Collection[str], *, row_limit: int) -> CheckedSQL:
    allowed_upper = {a.upper() for a in allowed}
    statements = _statements(sql.strip().rstrip(";"))
    if len(statements) != 1:
        raise UnsafeSQL(f"exactly one statement is allowed, got {len(statements)}")
    root = statements[0]
    if not isinstance(root, exp.Query):
        raise UnsafeSQL(f"only SELECT queries are allowed, got {root.key.upper()}")

    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise UnsafeSQL(f"{node.key.upper()} is not allowed: the agent only reads")

    for src in root.find_all(exp.From, exp.Join):
        if not isinstance(src.this, exp.Table | exp.Subquery):
            raise UnsafeSQL(
                f"only views and subqueries can be read, not {src.this.sql('snowflake')[:80]}"
            )

    ctes = {cte.alias_or_name.upper() for cte in root.find_all(exp.CTE)}
    views: list[str] = []
    for table in root.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or not NAME_RE.match(table.name):
            raise UnsafeSQL(f"{table.sql('snowflake')[:80]} is not an allowed view")
        name, db, catalog = table.name.upper(), table.db.upper(), table.catalog.upper()
        if not db and not catalog and name in ctes:
            continue
        if catalog not in ("", DATABASE) or db not in ("", AGENT_SCHEMA):
            raise UnsafeSQL(f"{table.sql('snowflake')} is outside the {AGENT_SCHEMA} views")
        if name not in allowed_upper:
            raise UnsafeSQL(
                f"{name} is not an allowed view; use only: {', '.join(sorted(allowed_upper))}"
            )
        if name.lower() not in views:
            views.append(name.lower())
    if not views:
        raise UnsafeSQL("the query must read at least one AGENT view")

    for func in root.find_all(exp.Func):
        fname = _function_name(func).upper()
        if "$" in fname or fname in DENIED_FUNCTIONS:
            raise UnsafeSQL(f"function {fname} is not allowed")

    limited = _limit(root, row_limit)
    return CheckedSQL(limited.sql(dialect="snowflake", pretty=True), views, row_limit)


def _limit(root: exp.Query, row_limit: int) -> exp.Query:
    """Cap the rows: keep a smaller LIMIT, otherwise set (or wrap with) LIMIT row_limit."""
    if isinstance(root, exp.Select):
        current = root.args.get("limit")
        value = None
        if current is not None and isinstance(current.expression, exp.Literal):
            try:
                value = int(current.expression.this)
            except ValueError:
                value = None
        if value is not None and value <= row_limit:
            return root
        if current is None or value is not None:
            return root.limit(row_limit)
    # set operations, or a LIMIT that isn't a plain number: wrap
    return exp.select("*").from_(root.subquery("q")).limit(row_limit)


def to_dialect(sql: str, dialect: str) -> str:
    """The checked Snowflake SQL in another dialect (DuckDB for tests and the CI fallback)."""
    if dialect == "snowflake":
        return sql
    return sqlglot.transpile(sql, read="snowflake", write=dialect)[0]

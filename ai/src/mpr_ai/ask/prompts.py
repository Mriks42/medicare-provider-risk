"""Prompts and output schemas for "Ask the data". The system prompts are fixed text (cacheable);
everything that varies (views, data context, question, result) goes in the user message."""

from __future__ import annotations

import json
from typing import Any

SQL_SYSTEM = """\
You write one Snowflake SQL query that answers an investigator's question about Medicare Part B \
providers, using only the read-only views you are given.

Rules:
- Use only the views listed under "Views", written as AGENT.<VIEW>. No other tables exist for you.
- Write exactly one SELECT statement (WITH and UNION are fine). Never write, create, alter, call \
or set anything.
- Snowflake SQL: IFF, MEDIAN, QUALIFY, ILIKE and DATE functions are available.
- States are two-letter codes ('TX'). Specialty names are title case ('Internal Medicine', \
'Nurse Practitioner'); use ILIKE when unsure of the exact spelling.
- Select only the columns that answer the question, with clear aliases for computed columns. For \
"top N" or "which ... most" questions, ORDER BY the measure and LIMIT N (LIMIT 1 for "which"). \
For trends, one row per year ordered by year.
- Percentages are 0-100 (100.0 * ...). Never return more than 500 rows.
- If the views cannot answer the question, return an empty "sql" and explain why in "note".

A risk tier is a prioritization for investigators, not a fraud verdict.
"""

SQL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sql": {"type": "string", "description": "One Snowflake SELECT statement, or empty."},
        "note": {"type": "string", "description": "Short note on assumptions, or why no SQL."},
    },
    "required": ["sql", "note"],
    "additionalProperties": False,
}

ANSWER_SYSTEM = """\
You answer an investigator's question in one to three plain sentences, using only the query \
result you are given (it is also shown to them as a table).

Rules:
- Use only numbers that appear in the result. You may round them (say "about"). Do not compute \
new numbers such as sums, differences or percentages that are not in the result.
- Write numbers with thousands separators (12,968) and money with a dollar sign ($1.2 million).
- If the result is empty, say that no rows matched.
- Name states, specialties and years as they appear in the result.
- Never call a provider fraudulent or guilty: a risk tier is a prioritization, not a verdict.
"""

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def sql_user(question: str, views_text: str, context: str) -> str:
    return f"Data context:\n{context}\n\nViews:\n{views_text}\n\nQuestion: {question}"


def refine_user(question: str, views_text: str, context: str, sql: str, problem: str) -> str:
    return (
        f"{sql_user(question, views_text, context)}\n\n"
        f"Your previous query:\n{sql}\n\nProblem: {problem}\n"
        "Write a corrected query (or an empty sql if the question can't be answered)."
    )


def answer_user(
    question: str,
    sql: str,
    columns: list[str],
    rows: list[list[Any]],
    total: int,
    truncated: bool,
    *,
    masked: bool = False,
) -> str:
    shown = {"columns": columns, "rows": rows}
    more = (
        f"The result has {total} rows; the first {len(rows)} are shown."
        if total > len(rows)
        else f"The result has {total} rows."
    )
    if truncated:
        more += " It was cut at the row limit."
    if masked:
        more += (
            " This is a privacy demo: names show as pseudonyms like 'Provider K7Q2M', and "
            "NPIs, cities and ZIP codes as 'hidden'. They are not missing; refer to providers by "
            "their pseudonym and don't comment on the hidden fields."
        )
    return (
        f"Question: {question}\n\nSQL that ran:\n{sql}\n\n{more}\n"
        f"Result (JSON):\n{json.dumps(shown, default=str)}"
    )

""" "Ask the data": question -> relevant views -> SQL (LLM) -> safety check -> Snowflake -> answer.

1. Schema retrieval picks the K most relevant allow-listed views; only those go to the LLM.
2. The LLM writes one SELECT. safety.check_sql rejects anything else and enforces the row limit.
3. It runs as AGENT_READER (read-only, 30 s). If it is rejected, fails, or returns no rows, the
   LLM gets ONE chance to fix it (with the error and a few more views).
4. The LLM writes a short answer from the result. Every number in it must appear in the result
   (numbers.py); sentences with unsupported numbers or verdict language are removed and logged.
5. A chart is picked from the result's shape (chart.py). The investigator sees the answer, the
   table, the chart and the exact SQL that ran.
Every SQL attempt and LLM call is returned for logging (app.ask_queries, app.llm_calls).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, text

from mpr_ai.ask import prompts
from mpr_ai.ask.backend import AgentBackend
from mpr_ai.ask.chart import chart_spec
from mpr_ai.ask.safety import UnsafeSQL, check_sql
from mpr_ai.ask.schema import SchemaIndex, allowed_views
from mpr_ai.guard import verdict_language
from mpr_ai.llm import LLM, LLMCall, LLMError
from mpr_ai.numbers import Value, find_numbers, split_sentences, unsupported, values_in_text

LABEL = "AI-generated answer; every number was checked against the query result."
K_VIEWS = 4
K_VIEWS_REFINE = 6


@dataclass
class Attempt:
    n: int
    sql_proposed: str
    sql: str | None = None  # what ran, after the safety check
    status: str = ""  # ok | empty | error | rejected | no_sql
    error: str | None = None
    rows: int = 0
    truncated: bool = False
    elapsed_ms: int = 0
    credits_est: Decimal = Decimal(0)
    query_id: str | None = None
    views: list[str] = field(default_factory=list)


@dataclass
class Removal:
    sentence: str
    reason: str
    detail: str = ""


@dataclass
class AskOutcome:
    question: str
    status: str = "failed"  # answered | no_rows | unanswerable | failed
    answer: str = ""
    note: str = ""
    sql: str | None = None
    views_offered: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    truncated: bool = False
    chart: dict[str, Any] | None = None
    attempts: list[Attempt] = field(default_factory=list)
    llm_calls: list[LLMCall] = field(default_factory=list)
    removed: list[Removal] = field(default_factory=list)
    backend: str = ""

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.llm_calls), Decimal(0))

    @property
    def credits_est(self) -> Decimal:
        return sum((a.credits_est for a in self.attempts), Decimal(0))

    def result(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "status": self.status,
            "answer": self.answer,
            "label": LABEL,
            "note": self.note,
            "sql": self.sql,
            "views_offered": self.views_offered,
            "columns": self.columns,
            "rows": self.rows,
            "row_count": len(self.rows),
            "truncated": self.truncated,
            "chart": self.chart,
            "attempts": [{**asdict(a), "credits_est": float(a.credits_est)} for a in self.attempts],
            "removed": [asdict(r) for r in self.removed],
            "llm_calls": [c.to_dict() for c in self.llm_calls],
            "cost_usd": float(self.cost_usd),
            "credits_est": float(self.credits_est),
            "backend": self.backend,
        }


class AskAgent:
    def __init__(
        self,
        llm: LLM,
        backend: AgentBackend,
        schema: SchemaIndex,
        *,
        context: str = "",
        row_limit: int = 500,
        answer_rows: int = 50,
        mask: Callable[[list[str], list[list[Any]]], list[list[Any]]] | None = None,
        allowed: frozenset[str] | None = None,
    ) -> None:
        self.llm = llm
        self.backend = backend
        self.schema = schema
        self.context = context
        self.row_limit = row_limit
        self.answer_rows = answer_rows
        self.mask = mask
        self.allowed = allowed or allowed_views()

    def _views_text(self, question: str, k: int) -> tuple[str, list[str]]:
        views = [v for v, _ in self.schema.search(question, k=k)]
        return "\n\n".join(v.prompt_text() for v in views), [v.name for v in views]

    def _llm(self, out: AskOutcome, **kwargs: Any) -> dict[str, Any]:
        try:
            result = self.llm.complete_json(**kwargs)
        except LLMError as e:
            if e.call:
                out.llm_calls.append(e.call)
            raise
        out.llm_calls.append(result.call)
        return result.data

    def _attempt(self, out: AskOutcome, n: int, sql: str, tag: str) -> Attempt:
        a = Attempt(n, sql_proposed=sql)
        if not sql.strip():
            a.status = "no_sql"
            return a
        try:
            checked = check_sql(sql, self.allowed, row_limit=self.row_limit)
        except UnsafeSQL as e:
            a.status, a.error = "rejected", str(e)
            return a
        a.sql, a.views = checked.sql, checked.views
        try:
            res = self.backend.run(checked.sql, limit=self.row_limit, tag=f"{tag}:{n}")
        except Exception as e:  # Snowflake errors, timeouts: the LLM may fix it once
            a.status, a.error = "error", f"{type(e).__name__}: {str(e).splitlines()[0][:400]}"
            return a
        a.rows, a.truncated, a.elapsed_ms = len(res.rows), res.truncated, res.elapsed_ms
        a.credits_est, a.query_id = res.credits_est, res.query_id
        a.status = "ok" if res.rows else "empty"
        out.columns, out.rows, out.truncated = res.columns, res.rows, res.truncated
        return a

    def ask(self, question: str, *, tag: str = "mpr:ask") -> AskOutcome:
        out = AskOutcome(question=question, backend=self.backend.name)
        views_text, names = self._views_text(question, K_VIEWS)
        out.views_offered = names
        data = self._llm(
            out,
            purpose="ask_sql",
            system=prompts.SQL_SYSTEM,
            user=prompts.sql_user(question, views_text, self.context),
            schema=prompts.SQL_SCHEMA,
            max_tokens=4000,
        )
        out.note = str(data.get("note", ""))
        attempt = self._attempt(out, 1, str(data.get("sql", "")), tag)
        out.attempts.append(attempt)

        if attempt.status in ("rejected", "error", "empty"):
            problem = (
                "it returned no rows; check filters and spellings"
                if attempt.status == "empty"
                else attempt.error or attempt.status
            )
            views_text, names = self._views_text(question, K_VIEWS_REFINE)
            out.views_offered = list(dict.fromkeys(out.views_offered + names))
            data = self._llm(
                out,
                purpose="ask_sql_refine",
                system=prompts.SQL_SYSTEM,
                user=prompts.refine_user(
                    question, views_text, self.context, attempt.sql or attempt.sql_proposed, problem
                ),
                schema=prompts.SQL_SCHEMA,
                max_tokens=4000,
            )
            out.note = str(data.get("note", "")) or out.note
            # an empty first result stands unless the retry runs (ok or empty)
            kept = (out.columns, out.rows, out.truncated)
            attempt = self._attempt(out, 2, str(data.get("sql", "")), tag)
            out.attempts.append(attempt)
            if attempt.status not in ("ok", "empty") and out.attempts[0].status == "empty":
                out.columns, out.rows, out.truncated = kept
                attempt = out.attempts[0]

        if attempt.status == "no_sql":
            out.status = "unanswerable"
            out.answer = out.note or "These views can't answer that question."
            return out
        if attempt.status not in ("ok", "empty"):
            out.status = "failed"
            out.answer = "The query could not be run. The SQL and the error are shown below."
            out.sql = attempt.sql or attempt.sql_proposed
            return out

        out.sql = attempt.sql
        masked = False
        if self.mask:
            before = out.rows
            out.rows = self.mask(out.columns, out.rows)
            masked = out.rows != before
        if attempt.status == "empty":
            out.status = "no_rows"
            out.answer = "No rows matched the question."
            return out

        out.status = "answered"
        out.chart = chart_spec(out.columns, out.rows)
        data = self._llm(
            out,
            purpose="ask_answer",
            system=prompts.ANSWER_SYSTEM,
            user=prompts.answer_user(
                question,
                out.sql or "",
                out.columns,
                out.rows[: self.answer_rows],
                len(out.rows),
                out.truncated,
                masked=masked,
            ),
            schema=prompts.ANSWER_SCHEMA,
            max_tokens=1500,
            effort="low",
        )
        out.answer = self._checked_answer(out, str(data.get("answer", "")), question)
        return out

    def _checked_answer(self, out: AskOutcome, answer: str, question: str) -> str:
        allowed = [Value(float(v), "number") for r in out.rows for v in r if _is_number(v)]
        allowed += [Value(float(v), "money") for r in out.rows for v in r if _is_number(v)]
        allowed += [Value(float(v), "percent") for r in out.rows for v in r if _is_number(v)]
        allowed += [Value(float(v), "year") for r in out.rows for v in r if _is_year(v)]
        # numbers written inside text cells count too ("Medicare payment was down 90% ...")
        allowed += [n for r in out.rows for v in r if isinstance(v, str) for n in values_in_text(v)]
        allowed += [Value(float(len(out.rows)), "count")]
        allowed += [
            Value(n.value, n.kind if n.kind != "ordinal" else "count")
            for n in find_numbers(question)
        ]
        kept = []
        for sentence in split_sentences(answer):
            bad = unsupported(sentence, allowed)
            verdict = verdict_language(sentence)
            if bad:
                out.removed.append(Removal(sentence, "number not in the result", ", ".join(bad)))
            elif verdict:
                out.removed.append(Removal(sentence, "verdict language", verdict))
            else:
                kept.append(sentence)
        if kept:
            return " ".join(kept)
        return f"The query returned {len(out.rows)} row{'s' if len(out.rows) != 1 else ''}; see the table."


def data_context(engine: Engine) -> str:
    """Which years exist, for the SQL prompt (read from the serving tables in Postgres)."""
    with engine.connect() as conn:
        latest = conn.execute(text("select max(data_year) from serving.peer_groups")).scalar()
        scored = conn.execute(
            text("select min(data_year), max(data_year) from serving.provider_scores")
        ).first()
        billing = conn.execute(
            text("select min(data_year), max(data_year) from serving.provider_years")
        ).first()
    lines = []
    if billing and billing[0]:
        lines.append(
            f"- Billing data (provider_billing, state_summary, specialty_summary) covers "
            f"{billing[0]}-{billing[1]}."
        )
    if latest:
        lines.append(
            f"- The risk list (providers) and peer_groups are for {latest}, the latest scored year."
        )
    if scored and scored[0]:
        lines.append(f"- Risk history (provider_risk_history) covers {scored[0]}-{scored[1]}.")
    lines.append("- 'This year' means the latest scored year; 'last year' the year before it.")
    return "\n".join(lines)


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _is_year(v: Any) -> bool:
    return isinstance(v, int) and 1900 <= v <= 2100

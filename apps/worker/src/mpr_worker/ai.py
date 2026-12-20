"""The worker's AI jobs (M7): `ask` ("Ask the data") and `brief` (provider brief).

A job kind is offered only when it can run: both need the LLM key; `ask` also needs the
read-only Snowflake agent user's key, `brief` the guidance index in Postgres (built with the
configured embedding model). The worker publishes the kinds it runs in app.workers, and the API
shows AI features only while such a worker is alive. Without ANTHROPIC_API_KEY, nothing here is
offered and the rest of the app works.

Every LLM call, every SQL attempt and every sentence a checker removed is written to the app
schema (llm_calls, ask_queries, ai_removals) in the same transaction that records the result.
"""

from __future__ import annotations

import logging
import time
from decimal import Decimal
from functools import cached_property
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from mpr_ai.ask.agent import AskAgent, AskOutcome, data_context
from mpr_ai.ask.backend import AgentBackend, SnowflakeAgentBackend
from mpr_ai.ask.schema import SchemaIndex, load_views
from mpr_ai.brief.facts import load_provider
from mpr_ai.brief.generate import BriefOutcome, generate_brief
from mpr_ai.embeddings import Embedder, get_embedder
from mpr_ai.llm import LLM, LLMCall, LLMError, build_llm
from mpr_ai.rag import retrieve
from mpr_common.jobs import Outcome
from mpr_common.masking import mask_table
from mpr_common.models import AiRemoval, AskQuery, Job, LlmCall
from mpr_common.settings import Settings

log = logging.getLogger("mpr_worker.ai")
CONTEXT_TTL = 600.0


class AIRuntime:
    def __init__(
        self,
        settings: Settings,
        engine: Engine,
        *,
        llm: LLM | None = None,
        backend: AgentBackend | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.llm = llm or build_llm(
            settings.anthropic_api_key, settings.llm_model, settings.llm_effort
        )
        if backend is None and SnowflakeAgentBackend.configured(settings):
            backend = SnowflakeAgentBackend(settings)
        self.backend = backend
        self._embedder = embedder
        self._context: tuple[float, str] | None = None

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = get_embedder(self.settings.embedding_model)
        return self._embedder

    @cached_property
    def schema_index(self) -> SchemaIndex:
        return SchemaIndex(load_views(), self.embedder)

    def guidance_ready(self) -> tuple[bool, str]:
        try:
            info = retrieve.index_info(self.engine)
        except Exception as e:
            return False, f"guidance index unreadable: {type(e).__name__}"
        if not info:
            return False, "no guidance passages in Postgres (run the guidance job and the export)"
        if info["models"] != 1 or info["model"] != self.embedder.name:
            return (
                False,
                f"guidance embedded with {info['model']}, worker uses {self.embedder.name}",
            )
        return True, f"{info['chunks']} passages"

    def kinds(self) -> tuple[list[str], dict[str, str]]:
        """The AI job kinds this worker can run, and why the others are off."""
        kinds: list[str] = []
        why: dict[str, str] = {}
        if self.llm is None:
            return [], {"ask": "no ANTHROPIC_API_KEY", "brief": "no ANTHROPIC_API_KEY"}
        if self.backend is not None:
            kinds.append("ask")
        else:
            why["ask"] = "Snowflake agent user not configured"
        ok, detail = self.guidance_ready()
        if ok:
            kinds.append("brief")
        else:
            why["brief"] = detail
        return kinds, why

    def context(self) -> str:
        """Facts about the data for the SQL prompt (which years exist), cached for 10 minutes."""
        now = time.monotonic()
        if self._context and now - self._context[0] < CONTEXT_TTL:
            return self._context[1]
        value = data_context(self.engine)
        self._context = (now, value)
        return value


def _usage(calls: list[LLMCall]) -> tuple[Decimal, int, int]:
    return (
        sum((c.cost_usd for c in calls), Decimal(0)),
        sum(c.input_tokens + c.cache_read_tokens + c.cache_write_tokens for c in calls),
        sum(c.output_tokens for c in calls),
    )


def _llm_rows(job: Job, calls: list[LLMCall]) -> list[LlmCall]:
    return [
        LlmCall(
            job_id=job.id,
            purpose=c.purpose,
            model=c.model,
            input_tokens=c.input_tokens,
            output_tokens=c.output_tokens,
            cache_read_tokens=c.cache_read_tokens,
            cache_write_tokens=c.cache_write_tokens,
            cost_usd=c.cost_usd,
            latency_ms=c.latency_ms,
            stop_reason=c.stop_reason,
        )
        for c in calls
    ]


def _record_failed_call(engine: Engine, job: Job, e: LLMError) -> None:
    """A refusal or broken answer still cost money: log the call before the attempt fails."""
    if e.call is None:
        return
    with Session(engine) as s, s.begin():
        s.add_all(_llm_rows(job, [e.call]))
    e.cost_usd = e.call.cost_usd  # type: ignore[attr-defined]  # picked up by the worker loop


def record_ask(session: Session, job: Job, out: AskOutcome) -> None:
    session.add_all(_llm_rows(job, out.llm_calls))
    for a in out.attempts:
        session.add(
            AskQuery(
                job_id=job.id,
                user_id=job.created_by,
                question=out.question,
                attempt=a.n,
                sql_proposed=a.sql_proposed,
                sql_ran=a.sql,
                status=a.status,
                rows=a.rows,
                truncated=a.truncated,
                elapsed_ms=a.elapsed_ms,
                credits_est=a.credits_est,
                query_id=a.query_id,
                backend=out.backend,
                error=a.error,
            )
        )
    for r in out.removed:
        session.add(
            AiRemoval(
                job_id=job.id,
                kind="ask_answer",
                sentence=r.sentence,
                reason=r.reason,
                detail=r.detail,
            )
        )


def record_brief(session: Session, job: Job, out: BriefOutcome) -> None:
    session.add_all(_llm_rows(job, out.llm_calls))
    for v in out.removed:
        session.add(
            AiRemoval(
                job_id=job.id,
                kind="brief",
                npi=out.npi,
                section=v.sentence.section,
                sentence=v.sentence.text,
                reason=v.reason,
                detail=v.detail,
            )
        )


def run_ask(job: Job, ai: AIRuntime) -> Outcome:
    if ai.llm is None or ai.backend is None:
        raise RuntimeError("Ask the data is not available on this worker")
    question = " ".join(str((job.payload or {}).get("question", "")).split())[:500]
    if len(question) < 3:
        raise ValueError("empty question")
    agent = AskAgent(
        ai.llm,
        ai.backend,
        ai.schema_index,
        context=ai.context(),
        row_limit=ai.settings.ask_row_limit,
        answer_rows=ai.settings.ask_answer_rows,
        mask=mask_table,
    )
    try:
        out = agent.ask(question, tag=f"mpr:ask:{job.id}")
    except LLMError as e:
        _record_failed_call(ai.engine, job, e)
        raise
    with Session(ai.engine) as s, s.begin():
        record_ask(s, job, out)
    cost, tokens_in, tokens_out = _usage(out.llm_calls)
    log.info(
        "ask %s: %s, %d attempt(s), %d rows, $%s, ~%s credits",
        job.id, out.status, len(out.attempts), len(out.rows), cost, out.credits_est,
    )  # fmt: skip
    return Outcome(
        result=out.result(), cost_usd=cost, input_tokens=tokens_in, output_tokens=tokens_out
    )


def run_brief(job: Job, ai: AIRuntime) -> Outcome:
    if ai.llm is None:
        raise RuntimeError("Briefs are not available on this worker")
    npi = str((job.payload or {}).get("npi", ""))
    if not (npi.isdigit() and len(npi) == 10):
        raise ValueError("an NPI has 10 digits")
    data = load_provider(ai.engine, npi)

    def search(query: str) -> list[retrieve.Passage]:
        return retrieve.search(ai.engine, ai.embedder, query)

    try:
        out = generate_brief(ai.llm, data, search)
    except LLMError as e:
        _record_failed_call(ai.engine, job, e)
        raise
    with Session(ai.engine) as s, s.begin():
        record_brief(s, job, out)
    cost, tokens_in, tokens_out = _usage(out.llm_calls)
    log.info(
        "brief %s: %d of %d sentences kept, $%s", job.id, len(out.kept), len(out.verdicts), cost
    )
    result: dict[str, Any] = out.result(data.risk)
    return Outcome(result=result, cost_usd=cost, input_tokens=tokens_in, output_tokens=tokens_out)

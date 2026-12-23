"""AI features end to end with a fake LLM: Ask the data over the CI agent views (DuckDB), briefs
over the CI serving tables and pgvector, the worker's AI jobs and logs, and the API routes.

Real Postgres (conftest.app_db), real SQL checks, real retrieval; only the LLM is scripted.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from mpr_ai.ask.agent import AskAgent
from mpr_ai.ask.backend import DuckDBAgentBackend
from mpr_ai.ask.schema import SchemaIndex, load_views
from mpr_ai.embeddings import HashingEmbedder
from mpr_ai.llm import FakeLLM

REPO = Path(__file__).resolve().parents[1]
TOP_NPI = "1000000015"  # rank 1, high tier in the CI fixtures


@pytest.fixture(scope="module")
def backend(app_db: dict[str, Any]) -> DuckDBAgentBackend:
    return DuckDBAgentBackend(
        str(app_db["work"] / "ci.duckdb"), cwd=str(REPO / "dbt"), read_only=False
    )


@pytest.fixture(scope="module")
def schema() -> SchemaIndex:
    return SchemaIndex(load_views(), HashingEmbedder())


def question_of(user: str) -> str:
    return user.rsplit("Question: ", 1)[-1].split("\n", 1)[0]


SQL_FOR = {
    "How many high-tier providers are there?": "select count(*) as n from AGENT.PROVIDERS where risk_tier = 'high'",
    "Payment by year?": "select data_year, sum(medicare_payment_usd) as payment from AGENT.PROVIDER_BILLING group by data_year order by data_year",
    "Show the secret table": "select * from AGENT.SECRET",
    "Providers in Alaska?": "select count(*) as n from AGENT.PROVIDERS where state = 'AK' having count(*) > 0",
    "Names of high-tier providers?": "select npi, provider_name, city from AGENT.PROVIDERS where risk_tier = 'high'",
    "What is the weather?": "",
}


def ask_script(answer: str = "There is 1 high-tier provider.") -> Any:
    def script(purpose: str, system: str, user: str) -> dict[str, Any]:
        q = question_of(user)
        if purpose == "ask_sql":
            return {"sql": SQL_FOR[q], "note": "" if SQL_FOR[q] else "Not in these views."}
        if purpose == "ask_sql_refine":
            if q == "Show the secret table":
                return {
                    "sql": "select count(*) as n from AGENT.PROVIDERS",
                    "note": "used providers",
                }
            if q == "Providers in Alaska?":
                return {
                    "sql": "select count(*) as n from AGENT.PROVIDERS where state = 'AK'",
                    "note": "",
                }
        if purpose == "ask_answer":
            return {"answer": answer}
        raise AssertionError(purpose)

    return script


def test_agent_views_match_their_docs(backend: DuckDBAgentBackend) -> None:
    for view in load_views():
        res = backend.run(f"select * from AGENT.{view.name.upper()} limit 0", limit=1, tag="t")
        assert res.columns == [c.name for c in view.columns], view.name


def test_ask_answers_with_a_checked_number(
    backend: DuckDBAgentBackend, schema: SchemaIndex
) -> None:
    llm = FakeLLM(ask_script("There is 1 high-tier provider. That is 12% of all providers."))
    out = AskAgent(llm, backend, schema).ask("How many high-tier providers are there?")
    assert out.status == "answered"
    assert out.rows == [[1]] and out.columns == ["n"]
    assert out.sql and out.sql.endswith("LIMIT 500")
    # the second sentence's 12% is not in the result: removed and logged
    assert out.answer == "There is 1 high-tier provider."
    assert [(r.reason, r.detail) for r in out.removed] == [("number not in the result", "12%")]
    assert [c["purpose"] for c in llm.calls] == ["ask_sql", "ask_answer"]
    assert "AGENT.PROVIDERS" in llm.calls[0]["user"]  # the retrieved schema went to the LLM
    assert out.result()["label"].startswith("AI-generated")


def test_ask_picks_a_chart(backend: DuckDBAgentBackend, schema: SchemaIndex) -> None:
    out = AskAgent(FakeLLM(ask_script("Payments by year are in the table.")), backend, schema).ask(
        "Payment by year?"
    )
    assert out.chart == {"type": "line", "x": "data_year", "y": ["payment"]}
    assert [r[0] for r in out.rows] == [2021, 2022, 2023, 2024]


def test_ask_refines_once_after_a_rejected_query(
    backend: DuckDBAgentBackend, schema: SchemaIndex
) -> None:
    llm = FakeLLM(ask_script())
    out = AskAgent(llm, backend, schema).ask("Show the secret table")
    assert [a.status for a in out.attempts] == ["rejected", "ok"]
    assert "not an allowed view" in (out.attempts[0].error or "")
    assert "not an allowed view" in llm.calls[1]["user"]  # the error went back to the LLM
    assert out.status == "answered"


def test_ask_refines_once_after_an_empty_result(
    backend: DuckDBAgentBackend, schema: SchemaIndex
) -> None:
    out = AskAgent(FakeLLM(ask_script("No provider practices in Alaska: 0.")), backend, schema).ask(
        "Providers in Alaska?"
    )
    assert [a.status for a in out.attempts] == ["empty", "ok"]
    assert out.rows == [[0]]


def test_ask_says_when_the_views_cannot_answer(
    backend: DuckDBAgentBackend, schema: SchemaIndex
) -> None:
    llm = FakeLLM(ask_script())
    out = AskAgent(llm, backend, schema).ask("What is the weather?")
    assert out.status == "unanswerable" and out.answer == "Not in these views."
    assert len(llm.calls) == 1 and out.attempts[0].status == "no_sql"


def test_ask_masks_identities_in_demo_mode(
    backend: DuckDBAgentBackend, schema: SchemaIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpr_common import settings as settings_mod
    from mpr_common.masking import mask_table

    monkeypatch.setenv("MASK_PROVIDER_NAMES", "true")
    settings_mod.get_settings.cache_clear()
    try:
        llm = FakeLLM(ask_script("One provider is listed."))
        out = AskAgent(llm, backend, schema, mask=mask_table).ask("Names of high-tier providers?")
    finally:
        monkeypatch.delenv("MASK_PROVIDER_NAMES")
        settings_mod.get_settings.cache_clear()
    npi, name, city = out.rows[0]
    assert npi.startswith("hidden-") and name.startswith("Provider ") and city == "hidden"
    assert "PAT EXAMPLE" not in llm.calls[-1]["user"]  # the LLM never saw the real name
    assert "privacy demo" in llm.calls[-1]["user"]  # and knows hidden fields aren't missing


def test_answer_numbers_may_come_from_text_cells() -> None:
    from mpr_ai.ask.agent import AskOutcome

    agent = AskAgent(FakeLLM(ask_script()), backend=None, schema=None)  # type: ignore[arg-type]
    out = AskOutcome(
        question="Riskiest labs?", columns=["provider_name", "risk_rank", "top_reason"]
    )
    out.rows = [["Provider A", 27, "Medicare payment was down 90% from the year before."],
                ["Provider B", 130, "75% of beneficiaries were also on Medicaid."]]  # fmt: skip
    answer = (
        "Provider A (rank 27) saw payment fall 90%, and 75% of Provider B's patients were on "
        "Medicaid. Provider B's payment fell 60%."
    )
    kept = agent._checked_answer(out, answer, out.question)
    assert kept.startswith("Provider A (rank 27) saw payment fall 90%")
    assert [r.detail for r in out.removed] == ["60%"]  # a number in no cell is still removed


# --- briefs ------------------------------------------------------------------------------


def fact_id(user: str, starts: str) -> str:
    m = re.search(rf"^(F\d+): {re.escape(starts)}", user, re.M)
    assert m, starts
    return m.group(1)


def passage_quote(user: str, pid: str, words: int = 8) -> str:
    m = re.search(rf"^{pid} \[.*?\]: (.*)$", user, re.M)
    assert m
    return " ".join(m.group(1).split()[:words])


def brief_script(purpose: str, system: str, user: str) -> dict[str, Any]:
    assert purpose == "brief"
    risk, billing = fact_id(user, "Risk tier"), fact_id(user, "Billing in 2023")
    quote = passage_quote(user, "P1")
    return {
        "sentences": [
            {"section": "summary", "text": "The provider is in the high tier, rank 1 of 8 providers scored for 2023.",
             "facts": [risk], "passages": []},
            {"section": "billing", "text": "Medicare payment was $480,000 in 2023.", "facts": [billing], "passages": []},
            # planted: wrong number
            {"section": "billing", "text": "Medicare payment was $580,000 in 2023.", "facts": [billing], "passages": []},
            # planted: fabricated quote
            {"section": "guidance", "text": "OIG requires a review of every claim above ten dollars.",
             "facts": [], "passages": [{"id": "P1", "quote": "every claim above ten dollars must be reviewed"}]},
            # real quote, sentence built from it
            {"section": "guidance", "text": f"OIG guidance notes: {quote.lower()}.", "facts": [],
             "passages": [{"id": "P1", "quote": quote}]},
            # planted: verdict language
            {"section": "next_steps", "text": "The provider committed fraud in 2023.", "facts": [risk], "passages": []},
        ]
    }  # fmt: skip


def test_brief_keeps_supported_sentences_and_removes_planted_errors(app_db: dict[str, Any]) -> None:
    from mpr_ai.brief.facts import load_provider
    from mpr_ai.brief.generate import generate_brief
    from mpr_ai.rag import retrieve
    from mpr_common.db import get_engine

    engine = get_engine()
    data = load_provider(engine, TOP_NPI)
    emb = HashingEmbedder()
    llm = FakeLLM(brief_script)
    out = generate_brief(llm, data, lambda q: retrieve.search(engine, emb, q))

    prompt = llm.calls[0]["user"]
    assert "PAT EXAMPLE" not in prompt and TOP_NPI not in prompt  # no identity to the LLM
    assert len(out.passages) >= 2 and out.passages[0].pid == "P1"
    assert [v.kept for v in out.verdicts] == [True, True, False, False, True, False]
    assert [v.reason for v in out.removed] == [
        "number not in the cited sources",
        "quote not in the cited passage",
        "verdict language",
    ]
    result = out.result(data.risk)
    assert result["label"] == "AI-generated, verified against data"
    assert result["stats"] == {"proposed": 6, "kept": 3, "removed": 3}
    assert [s["key"] for s in result["sections"]] == ["summary", "billing", "guidance"]
    assert any(p["cited"] for p in result["passages"])


# --- worker jobs, logs, API ----------------------------------------------------------------


@pytest.fixture(scope="module")
def ai_ctx(app_db: dict[str, Any], backend: DuckDBAgentBackend) -> Any:
    from mpr_common.db import get_engine
    from mpr_common.settings import get_settings
    from mpr_common.storage import build_storage
    from mpr_worker.ai import AIRuntime
    from mpr_worker.handlers import Context

    def script(purpose: str, system: str, user: str) -> dict[str, Any]:
        if purpose == "brief":
            return brief_script(purpose, system, user)
        return ask_script()(purpose, system, user)

    settings = get_settings()
    engine = get_engine()
    ctx = Context(engine=engine, storage=build_storage(settings), settings=settings)
    ctx.ai = AIRuntime(
        settings, engine, llm=FakeLLM(script), backend=backend, embedder=HashingEmbedder()
    )
    return ctx


def test_worker_offers_ai_kinds_only_when_they_can_run(ai_ctx: Any, app_db: dict[str, Any]) -> None:
    from mpr_common.db import get_engine
    from mpr_common.settings import get_settings
    from mpr_worker.ai import AIRuntime
    from mpr_worker.handlers import Context, build_handlers

    handlers, why = build_handlers(ai_ctx)
    assert set(handlers) == {"provider_export", "ask", "brief"} and why == {}, why

    no_key = Context(engine=get_engine(), storage=ai_ctx.storage, settings=get_settings())
    no_key.ai = AIRuntime(
        get_settings(), get_engine(), embedder=HashingEmbedder()
    )  # no key in tests
    handlers, why = build_handlers(no_key)
    assert set(handlers) == {"provider_export"} and "ANTHROPIC_API_KEY" in why["ask"]

    other_model = AIRuntime(
        get_settings(), get_engine(), llm=ai_ctx.ai.llm, embedder=_Named("other-model")
    )
    assert other_model.guidance_ready()[0] is False  # vectors from another model are not comparable


class _Named(HashingEmbedder):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name


def _run_job(ai_ctx: Any, kind: str, payload: dict[str, Any]) -> Any:
    from sqlalchemy.orm import sessionmaker

    from mpr_common import jobs
    from mpr_common.db import get_engine, session_scope
    from mpr_common.models import Job
    from mpr_worker.handlers import build_handlers
    from mpr_worker.main import run_once

    with session_scope() as s:
        job_id = jobs.enqueue(s, kind, payload).id
    handlers, _ = build_handlers(ai_ctx)
    sessions = sessionmaker(bind=get_engine(), expire_on_commit=False)
    while run_once(sessions, ai_ctx, {kind: handlers[kind]}, "test-ai-worker"):
        pass
    with session_scope() as s:
        job = s.get(Job, job_id)
        assert job is not None
        s.expunge(job)
        return job


def test_ask_job_logs_sql_and_llm_calls(ai_ctx: Any) -> None:
    from sqlalchemy import select

    from mpr_common.db import session_scope
    from mpr_common.models import AskQuery, LlmCall

    job = _run_job(ai_ctx, "ask", {"question": "Show the secret table"})
    assert job.status == "succeeded", job.error
    assert job.result["status"] == "answered" and job.result["rows"] == [[8]]
    assert job.input_tokens and job.output_tokens and job.cost_usd is not None
    with session_scope() as s:
        attempts = s.scalars(
            select(AskQuery).where(AskQuery.job_id == job.id).order_by(AskQuery.attempt)
        ).all()
        calls = s.scalars(select(LlmCall).where(LlmCall.job_id == job.id)).all()
        assert [(a.status, a.backend) for a in attempts] == [
            ("rejected", "duckdb"),
            ("ok", "duckdb"),
        ]
        assert attempts[1].sql_ran and attempts[1].rows == 1
        assert [c.purpose for c in calls] == ["ask_sql", "ask_sql_refine", "ask_answer"]


def test_brief_job_logs_removed_sentences(ai_ctx: Any) -> None:
    from sqlalchemy import select

    from mpr_common.db import session_scope
    from mpr_common.models import AiRemoval

    job = _run_job(ai_ctx, "brief", {"npi": TOP_NPI})
    assert job.status == "succeeded", job.error
    assert job.result["stats"]["removed"] == 3
    with session_scope() as s:
        removed = s.scalars(select(AiRemoval).where(AiRemoval.job_id == job.id)).all()
        assert {(r.kind, r.npi) for r in removed} == {("brief", TOP_NPI)}
        assert sorted(r.reason for r in removed) == [
            "number not in the cited sources", "quote not in the cited passage", "verdict language"]  # fmt: skip


# --- API -------------------------------------------------------------------------------------

PASSWORD = "correct horse battery staple"


@pytest.fixture(scope="module")
def client(app_db: dict[str, Any]) -> Iterator[TestClient]:
    from mpr_api.main import create_app

    with TestClient(create_app()) as c:
        yield c
    from mpr_common.db import session_scope
    from mpr_common.models import Worker

    with session_scope() as s:  # leave no live "worker" behind for other test modules
        s.query(Worker).delete()


@pytest.fixture(scope="module")
def auth(client: TestClient) -> dict[str, str]:
    from mpr_api.auth import hash_password
    from mpr_common.db import session_scope
    from mpr_common.models import User

    email = f"ai-{uuid.uuid4().hex[:6]}@example.org"
    with session_scope() as s:
        s.add(
            User(
                email=email,
                name="AI tester",
                role="investigator",
                password_hash=hash_password(PASSWORD),
            )
        )
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _beat(kinds: list[str]) -> None:
    from sqlalchemy.orm import sessionmaker

    from mpr_common.db import get_engine
    from mpr_worker.main import heartbeat

    heartbeat(sessionmaker(bind=get_engine()), "api-test-worker", kinds, datetime.now(UTC), {})


def test_ai_routes_need_a_live_worker(client: TestClient, auth: dict[str, str]) -> None:
    from mpr_common.db import session_scope
    from mpr_common.models import Worker

    with session_scope() as s:
        s.query(Worker).delete()
    assert client.get("/api/meta", headers=auth).json()["ai_features"] == []
    assert (
        client.post("/api/ai/ask", json={"question": "How many?"}, headers=auth).status_code == 503
    )
    assert client.post(f"/api/providers/{TOP_NPI}/brief", headers=auth).status_code == 503

    _beat(["provider_export", "ask", "brief"])
    assert client.get("/api/meta", headers=auth).json()["ai_features"] == ["ask", "brief"]
    r = client.post(
        "/api/ai/ask", json={"question": "  How many   high-tier providers?  "}, headers=auth
    )
    assert r.status_code == 202 and r.json()["kind"] == "ask"
    assert r.json()["payload"] == {"question": "How many high-tier providers?"}
    assert client.post("/api/ai/ask", json={"question": "x"}, headers=auth).status_code == 422
    assert client.post("/api/providers/9999999999/brief", headers=auth).status_code == 404
    r = client.post(f"/api/providers/{TOP_NPI}/brief", headers=auth)
    assert r.status_code == 202
    latest = client.get(f"/api/providers/{TOP_NPI}/brief", headers=auth).json()
    assert latest["id"] == r.json()["id"]
    assert [j["kind"] for j in client.get("/api/jobs?kind=ask", headers=auth).json()] == ["ask"]
    assert client.post("/api/ai/ask", json={"question": "Hi"}, headers={}).status_code == 401


def test_ai_daily_limit(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpr_common import settings as settings_mod

    _beat(["ask"])
    monkeypatch.setenv("AI_DAILY_JOBS_PER_USER", "2")
    settings_mod.get_settings.cache_clear()
    try:
        # the previous test already used 2 AI jobs for this user
        r = client.post("/api/ai/ask", json={"question": "One more?"}, headers=auth)
        assert r.status_code == 429 and "Daily limit" in r.json()["detail"]
    finally:
        monkeypatch.delenv("AI_DAILY_JOBS_PER_USER")
        settings_mod.get_settings.cache_clear()


def test_health_reports_ai_usage(client: TestClient, auth: dict[str, str]) -> None:
    ai = client.get("/api/health", headers=auth).json()["ai"]
    assert ai["days"] == 30
    assert {r["purpose"] for r in ai["llm"]} >= {"ask_sql", "ask_answer", "brief"}
    assert ai["ask"]["questions"] >= 1
    assert {r["reason"] for r in ai["removals"]} >= {"verdict language"}


def test_question_set_is_well_formed() -> None:
    data = yaml.safe_load((REPO / "ai/src/mpr_ai/eval/data/ask_questions.yaml").read_text())
    qs = data["questions"]
    views = {v.name for v in load_views()}
    assert len(qs) == 50 and len({q["id"] for q in qs}) == 50
    for q in qs:
        assert set(q.get("views") or []) | set(q.get("views_any") or []) <= views, q["id"]
        assert q.get("views") or q.get("views_any"), q["id"]
        assert "AGENT." not in q["reference_sql"].upper(), "references must not use the agent views"


def test_worker_loads_the_embedding_model_before_the_first_ai_job() -> None:
    """The first Ask-the-data question after a start took 51 s on the AWS worker while the model
    loaded (M8); the worker now loads it at start, only when it runs AI jobs."""
    from mpr_worker.main import warm_up

    class Recorder:
        def __init__(self) -> None:
            self.calls: list[list[str]] = []

        def embed(self, texts: list[str], *, query: bool = False) -> Any:
            self.calls.append(texts)
            return HashingEmbedder().embed(texts, query=query)

    class Runtime:
        def __init__(self) -> None:
            self.embedder = Recorder()

    ai = Runtime()
    warm_up(ai, ["provider_export"])  # no AI jobs: nothing to load
    assert ai.embedder.calls == []
    warm_up(ai, ["provider_export", "ask", "brief"])
    assert ai.embedder.calls == [["warm-up"]]
    warm_up(None, ["ask"])  # no AI runtime (no key): nothing to do

    class Broken:
        @property
        def embedder(self) -> Any:
            raise RuntimeError("no model files")

    warm_up(Broken(), ["brief"])  # logged, never raised: the first job tries again

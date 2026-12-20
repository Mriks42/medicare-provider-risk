"""AI evaluation: python -m mpr_ai.eval.run --part <part> [--part ...]   (make ai-eval)

Parts (results are kept per part in data/ai_eval/results.json; docs/ai_eval.md is rewritten
from all parts after every run, so parts can run on different days):

  guidance  guidance retrieval recall@k on 30 cases: production search (pgvector), and the two
            candidate embedding models compared in memory                       (no LLM)
  schema    schema retrieval: are the needed views among the top k, 50 questions  (no LLM)
  checker   brief checker on 30 providers: correct-by-construction briefs (false removals) and
            7 kinds of planted errors (catch rate)                              (no LLM)
  ask       Ask the data on 50 questions vs independently computed answers: exact match,
            latency, cost, Snowflake credits                  (LLM + Snowflake as AGENT_READER)
  brief     real briefs for the same 30 providers: sentences kept/removed and why, latency,
            cost; planted errors in the LLM's own kept sentences                         (LLM)
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import Engine, text

from mpr_ai.ask.agent import AskAgent, data_context
from mpr_ai.ask.backend import SnowflakeAgentBackend, jsonable
from mpr_ai.ask.schema import SchemaIndex, load_views
from mpr_ai.brief.checker import check_brief
from mpr_ai.brief.facts import build_facts, load_provider, retrieval_query
from mpr_ai.brief.generate import generate_brief
from mpr_ai.embeddings import Embedder, SentenceTransformerEmbedder, get_embedder
from mpr_ai.eval.briefs import ERROR_TYPES, plant, template_brief
from mpr_ai.eval.compare import match
from mpr_ai.eval.metrics import RetrievalScore, first_hit
from mpr_ai.eval.retrieval import load_yaml, run_guidance_eval, run_schema_eval
from mpr_ai.llm import AnthropicLLM, LLMError
from mpr_ai.rag import retrieve
from mpr_ai.rag.retrieve import MemoryIndex, Passage
from mpr_common.db import get_engine
from mpr_common.settings import Settings, get_settings

log = logging.getLogger("mpr_ai.eval")
REPO = Path(__file__).resolve().parents[4]
RESULTS = REPO / "data" / "ai_eval" / "results.json"
REPORT = REPO / "docs" / "ai_eval.md"
COMPARE_MODELS = ["sentence-transformers/all-MiniLM-L6-v2", "BAAI/bge-small-en-v1.5"]
PARTS = ["guidance", "schema", "checker", "ask", "brief"]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- guidance ------------------------------------------------------------------------------


def load_passages(engine: Engine) -> tuple[list[Passage], np.ndarray, str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "select c.chunk_id, c.doc_id, c.page, c.text, c.embedding::text as emb, "
                "c.embedding_model, d.title, d.url, d.published_on, d.collection "
                "from serving.guidance_chunks c join serving.guidance_docs d using (doc_id) "
                "order by c.chunk_id"
            )
        ).all()
    passages = [
        Passage(r.chunk_id, r.doc_id, r.title, r.url,
                r.published_on.isoformat() if r.published_on else None, r.collection,
                r.page, r.text, 0.0)
        for r in rows
    ]  # fmt: skip
    matrix = np.array([json.loads(r.emb) for r in rows], dtype=np.float32)
    return passages, matrix, rows[0].embedding_model if rows else ""


def part_guidance(settings: Settings, engine: Engine) -> dict[str, Any]:
    cases = load_yaml("guidance_cases.yaml")["cases"]
    passages, matrix, model = load_passages(engine)
    embedder = get_embedder(settings.embedding_model)
    # production path: pgvector (HNSW) in Postgres, per-document cap, top 5
    prod = RetrievalScore()
    latencies = []
    details = []
    for c in cases:
        t = time.perf_counter()
        hits = retrieve.search(engine, embedder, c["query"])
        latencies.append((time.perf_counter() - t) * 1000)
        rank = first_hit([p.doc_id for p in hits], c["relevant"])
        prod.add(c["id"], rank)
        details.append(
            {"id": c["id"], "query": c["query"], "rank": rank, "top": [p.doc_id for p in hits]}
        )
    out: dict[str, Any] = {
        "ran_at": now(),
        "cases": len(cases),
        "documents": len({p.doc_id for p in passages}),
        "passages": len(passages),
        "model": model,
        "production": {**prod.to_dict(), "median_ms": round(statistics.median(latencies), 1)},
        "details": details,
        "comparison": {},
    }
    texts = [f"{p.title}\n{p.text}" for p in passages]
    for name in COMPARE_MODELS:
        emb = SentenceTransformerEmbedder(name)
        started = time.perf_counter()
        m = matrix if name == model else emb.embed(texts)
        seconds = time.perf_counter() - started
        score, _ = run_guidance_eval(MemoryIndex(passages, m, name), emb, cases)
        out["comparison"][name] = {
            **score.to_dict(),
            "embed_seconds": None if name == model else round(seconds, 1),
        }
    return out


# --- schema --------------------------------------------------------------------------------


def part_schema(settings: Settings, engine: Engine) -> dict[str, Any]:
    questions = load_yaml("ask_questions.yaml")["questions"]
    views = load_views()
    out: dict[str, Any] = {
        "ran_at": now(),
        "views": len(views),
        "questions": len(questions),
        "variants": {},
    }
    for name in COMPARE_MODELS:
        emb = get_embedder(name)
        for columns in (False, True):
            r = run_schema_eval(SchemaIndex(views, emb, columns=columns), questions)
            key = f"{name} | {'description + columns' if columns else 'description'}"
            out["variants"][key] = r.to_dict()
            if name == settings.embedding_model and not columns:
                out["production"] = {**r.to_dict(), "key": key}
                out["details"] = r.details
    # random baseline: chance that k random views cover a single-view question
    out["random_single_view"] = {f"covered@{k}": round(k / len(views), 3) for k in range(1, 6)}
    return out


# --- providers for the brief parts ---------------------------------------------------------


def sample_providers(engine: Engine, per_tier: int = 10) -> list[str]:
    """10 high, 10 elevated, 10 low tier, a fixed pseudo-random sample (same every run)."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "select npi from (select npi, tier, row_number() over (partition by tier "
                "order by md5(npi || 'mpr-ai-eval')) as i from serving.provider_risk) s "
                "where i <= :n order by tier, i"
            ),
            {"n": per_tier},
        ).all()
    return [r.npi for r in rows]


def _planted(
    verdicts_kept: list[Any], facts: list[Any], passages: list[Passage]
) -> dict[str, list[int]]:
    """For each error type: [planted, caught]."""
    counts = {e: [0, 0] for e in ERROR_TYPES}
    fact_list = facts
    for v in verdicts_kept:
        for error in ERROR_TYPES:
            bad = plant(error, v.sentence, fact_list, passages)
            if bad is None:
                continue
            counts[error][0] += 1
            counts[error][1] += int(not check_brief([bad], fact_list, passages)[0].kept)
    return counts


def _add(total: dict[str, list[int]], part: dict[str, list[int]]) -> None:
    for k, (n, c) in part.items():
        total.setdefault(k, [0, 0])
        total[k][0] += n
        total[k][1] += c


def part_checker(settings: Settings, engine: Engine) -> dict[str, Any]:
    embedder = get_embedder(settings.embedding_model)
    npis = sample_providers(engine)
    clean = removed = 0
    false_removals: list[dict[str, Any]] = []
    planted: dict[str, list[int]] = {}
    for npi in npis:
        data = load_provider(engine, npi)
        facts = build_facts(data)
        passages = retrieve.search(engine, embedder, retrieval_query(data, facts))
        sentences = template_brief(facts, passages)
        verdicts = check_brief(sentences, facts, passages)
        clean += len(verdicts)
        for v in verdicts:
            if not v.kept:
                removed += 1
                tier = data.risk["tier"] if data.risk else None
                false_removals.append({"tier": tier, **v.to_dict()})
        _add(planted, _planted([v for v in verdicts if v.kept], facts, passages))
    return {
        "ran_at": now(),
        "providers": len(npis),
        "clean_sentences": clean,
        "false_removals": removed,
        "false_removal_examples": false_removals[:5],
        "planted": {k: {"planted": n, "caught": c} for k, (n, c) in planted.items()},
    }


# --- ask -----------------------------------------------------------------------------------


def _pipeline_cursor(settings: Settings) -> Any:
    import snowflake.connector

    conn = snowflake.connector.connect(
        account=settings.snowflake_account,
        user=settings.snowflake_pipeline_user,
        private_key_file=settings.snowflake_pipeline_private_key_path,
        private_key_file_pwd=settings.snowflake_pipeline_private_key_passphrase or None,
        role=settings.snowflake_pipeline_role,
        warehouse=settings.snowflake_pipeline_warehouse,
        database=settings.snowflake_database,
        session_parameters={"QUERY_TAG": "mpr:ai-eval:reference", "TIMEZONE": "UTC"},
    )
    return conn.cursor()


def reference_answers(settings: Settings, questions: list[dict[str, Any]]) -> dict[str, Any]:
    cur = _pipeline_cursor(settings)
    out = {}
    for q in questions:
        cur.execute(q["reference_sql"])
        out[q["id"]] = {
            "columns": [d[0].lower() for d in cur.description],
            "rows": [[jsonable(v) for v in r] for r in cur.fetchall()],
        }
    cur.connection.close()
    return out


def part_ask(settings: Settings, engine: Engine, limit: int | None = None) -> dict[str, Any]:
    if not settings.ai_enabled:
        raise SystemExit("ANTHROPIC_API_KEY is not set: the ask part needs the LLM")
    questions = load_yaml("ask_questions.yaml")["questions"][:limit]
    refs = reference_answers(settings, questions)
    llm = AnthropicLLM(settings.anthropic_api_key, settings.llm_model, effort=settings.llm_effort)
    backend = SnowflakeAgentBackend(settings)
    agent = AskAgent(
        llm, backend, SchemaIndex(load_views(), get_embedder(settings.embedding_model)),
        context=data_context(engine), row_limit=settings.ask_row_limit,
        answer_rows=settings.ask_answer_rows,
    )  # fmt: skip
    rows = []
    for q in questions:
        started = time.perf_counter()
        try:
            out = agent.ask(q["question"], tag=f"mpr:ai-eval:{q['id']}")
            error = None
        except LLMError as e:
            out, error = None, str(e)
        seconds = time.perf_counter() - started
        ref = refs[q["id"]]
        ok, why = (False, error or "no result")
        if out is not None and out.status in ("answered", "no_rows"):
            ok, why = match(
                ref["columns"], ref["rows"], out.columns, out.rows, ordered=bool(q.get("ordered"))
            )
        rows.append(
            {
                "id": q["id"],
                "question": q["question"],
                "match": ok,
                "why": why,
                "status": out.status if out else "llm_error",
                "attempts": [a.status for a in out.attempts] if out else [],
                "views_offered": out.views_offered if out else [],
                "sql": out.sql if out else None,
                "answer": out.answer if out else None,
                "removed_sentences": len(out.removed) if out else 0,
                "seconds": round(seconds, 2),
                "cost_usd": float(out.cost_usd) if out else 0.0,
                "tokens_in": sum(
                    c.input_tokens + c.cache_read_tokens + c.cache_write_tokens
                    for c in out.llm_calls
                )
                if out
                else 0,
                "tokens_out": sum(c.output_tokens for c in out.llm_calls) if out else 0,
                "credits_est": float(out.credits_est) if out else 0.0,
                "expected": ref["rows"][:5],
                "got": out.rows[:5] if out else None,
            }
        )
        log.info("%s %s %.1fs %s", q["id"], "MATCH" if ok else "miss ", seconds, why)
    backend.close()
    secs = [r["seconds"] for r in rows]
    return {
        "ran_at": now(),
        "model": settings.llm_model,
        "effort": settings.llm_effort,
        "questions": len(rows),
        "exact_match": sum(r["match"] for r in rows),
        "refined": sum(len(r["attempts"]) > 1 for r in rows),
        "latency_p50_s": round(statistics.median(secs), 1),
        "latency_p90_s": round(float(np.percentile(secs, 90)), 1),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
        "cost_per_question_usd": round(sum(r["cost_usd"] for r in rows) / len(rows), 5),
        "tokens_in": sum(r["tokens_in"] for r in rows),
        "tokens_out": sum(r["tokens_out"] for r in rows),
        "credits_est": round(sum(r["credits_est"] for r in rows), 4),
        "details": rows,
    }


# --- brief ---------------------------------------------------------------------------------


def part_brief(settings: Settings, engine: Engine, limit: int | None = None) -> dict[str, Any]:
    if not settings.ai_enabled:
        raise SystemExit("ANTHROPIC_API_KEY is not set: the brief part needs the LLM")
    embedder: Embedder = get_embedder(settings.embedding_model)
    llm = AnthropicLLM(settings.anthropic_api_key, settings.llm_model, effort=settings.llm_effort)
    npis = sample_providers(engine)[:limit]
    per_provider: list[dict[str, Any]] = []
    reasons: dict[str, int] = {}
    planted: dict[str, list[int]] = {}
    examples: list[dict[str, Any]] = []
    for npi in npis:
        data = load_provider(engine, npi)
        started = time.perf_counter()
        try:
            out = generate_brief(llm, data, lambda q: retrieve.search(engine, embedder, q))
        except LLMError as e:
            per_provider.append({"tier": data.risk["tier"] if data.risk else None, "error": str(e)})
            continue
        seconds = time.perf_counter() - started
        for v in out.removed:
            reasons[v.reason] = reasons.get(v.reason, 0) + 1
            if len(examples) < 8:
                examples.append({"section": v.sentence.section, "text": v.sentence.text,
                                 "reason": v.reason, "detail": v.detail})  # fmt: skip
        _add(planted, _planted(out.kept, out.facts, out.passages))
        per_provider.append(
            {
                "tier": data.risk["tier"] if data.risk else None,
                "proposed": len(out.verdicts),
                "kept": len(out.kept),
                "removed": len(out.removed),
                "guidance_kept": sum(1 for v in out.kept if v.sentence.passages),
                "seconds": round(seconds, 2),
                "cost_usd": float(out.cost_usd),
                "tokens_in": sum(
                    c.input_tokens + c.cache_read_tokens + c.cache_write_tokens
                    for c in out.llm_calls
                ),
                "tokens_out": sum(c.output_tokens for c in out.llm_calls),
            }
        )
        log.info(
            "brief %d/%d kept %d of %d in %.1fs",
            len(per_provider),
            len(npis),
            len(out.kept),
            len(out.verdicts),
            seconds,
        )
    ok = [p for p in per_provider if "error" not in p]
    secs = [p["seconds"] for p in ok]
    return {
        "ran_at": now(),
        "model": settings.llm_model,
        "effort": settings.llm_effort,
        "providers": len(per_provider),
        "errors": len(per_provider) - len(ok),
        "proposed": sum(p["proposed"] for p in ok),
        "kept": sum(p["kept"] for p in ok),
        "removed": sum(p["removed"] for p in ok),
        "removed_by_reason": reasons,
        "removed_examples": examples,
        "briefs_with_guidance": sum(1 for p in ok if p["guidance_kept"]),
        "latency_p50_s": round(statistics.median(secs), 1) if secs else None,
        "latency_p90_s": round(float(np.percentile(secs, 90)), 1) if secs else None,
        "cost_usd": round(sum(p["cost_usd"] for p in ok), 4),
        "cost_per_brief_usd": round(sum(p["cost_usd"] for p in ok) / len(ok), 5) if ok else None,
        "tokens_in": sum(p["tokens_in"] for p in ok),
        "tokens_out": sum(p["tokens_out"] for p in ok),
        "planted": {k: {"planted": n, "caught": c} for k, (n, c) in planted.items()},
        "per_provider": per_provider,
    }


# --- main ----------------------------------------------------------------------------------


def load_results() -> dict[str, Any]:
    return json.loads(RESULTS.read_text()) if RESULTS.exists() else {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--part", action="append", choices=PARTS + ["all", "report"], default=[])
    parser.add_argument("--limit", type=int, help="only the first N questions / providers")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parts = PARTS if "all" in args.part else [p for p in args.part if p != "report"]
    settings = get_settings()
    engine = get_engine()
    results = load_results()
    runners = {
        "guidance": lambda: part_guidance(settings, engine),
        "schema": lambda: part_schema(settings, engine),
        "checker": lambda: part_checker(settings, engine),
        "ask": lambda: part_ask(settings, engine, args.limit),
        "brief": lambda: part_brief(settings, engine, args.limit),
    }
    for part in parts:
        log.info("running part %s", part)
        started = time.perf_counter()
        results[part] = runners[part]()
        results[part]["seconds"] = round(time.perf_counter() - started, 1)
        RESULTS.parent.mkdir(parents=True, exist_ok=True)
        RESULTS.write_text(json.dumps(results, indent=1, default=_json_default))
    from mpr_ai.eval.report import write_report

    write_report(results, REPORT)
    print(f"results: {RESULTS}\nreport:  {REPORT}")


def _json_default(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, np.generic):
        return v.item()
    return str(v)


if __name__ == "__main__":
    main()

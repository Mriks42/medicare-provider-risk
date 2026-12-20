"""Provider brief: computed facts + retrieved OIG guidance -> LLM -> deterministic checker.

The LLM sees ONLY the facts (facts.py) and the guidance passages (classic RAG over the OIG
corpus, pgvector). It returns sentences with their citations; checker.py keeps a sentence only if
its numbers match the cited facts and its quotes are in the cited passages. Removed sentences are
returned for logging. The result is labelled "AI-generated, verified against data".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from mpr_ai.brief.checker import Sentence, Verdict, check_brief
from mpr_ai.brief.facts import DISCLAIMER, Fact, ProviderData, build_facts, retrieval_query
from mpr_ai.llm import LLM, LLMCall, LLMError
from mpr_ai.rag.retrieve import Passage

LABEL = "AI-generated, verified against data"
SECTIONS = [
    ("summary", "Summary"),
    ("billing", "Billing pattern"),
    ("peers", "Compared with peers"),
    ("guidance", "Relevant OIG guidance"),
    ("next_steps", "Suggested review steps"),
]

SYSTEM = f"""\
You write a short brief about one Medicare Part B provider for a fraud investigator, using only \
the computed facts (F1, F2, ...) and the OIG guidance passages (P1, P2, ...) you are given.

Rules:
- Use only those facts and passages; add no outside knowledge.
- Every sentence lists the facts it relies on in "facts". A sentence about guidance cites the \
passage in "passages" with a quote: 4 to 30 words copied exactly from that passage.
- Copy numbers as they appear in the facts, or round them (e.g. $1,234,567 -> $1.2 million). \
Never compute new numbers (no differences, ratios or percentages that are not in the facts).
- Call the provider "the provider". {DISCLAIMER} Never say or imply that the provider committed \
fraud, is guilty or acted illegally; describe patterns and what an investigator could review.
- Sections, in order: summary (2-3 sentences: tier, rank, main reasons), billing (2-4 sentences \
on volumes, payments and changes), peers (1-3 sentences against specialty peers), guidance \
(1-3 sentences on what the passages say about patterns like these; none if no passage is \
relevant), next_steps (2-3 concrete review steps, each tied to a fact or passage).
- Plain, neutral English. No headings or bullet characters inside sentences.
"""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string", "enum": [k for k, _ in SECTIONS]},
                    "text": {"type": "string"},
                    "facts": {"type": "array", "items": {"type": "string"}},
                    "passages": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "quote": {"type": "string"},
                            },
                            "required": ["id", "quote"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["section", "text", "facts", "passages"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}


def user_prompt(facts: list[Fact], passages: list[Passage]) -> str:
    lines = ["Facts:"]
    lines += [f"{f.id}: {f.text}" for f in facts]
    lines.append("")
    lines.append("Guidance passages:")
    if not passages:
        lines.append("(none)")
    for p in passages:
        date = p.published or "date not listed"
        lines.append(f'{p.pid} ["{p.title}", OIG, {date}]: {p.text}')
    return "\n".join(lines)


@dataclass
class BriefOutcome:
    npi: str
    facts: list[Fact] = field(default_factory=list)
    passages: list[Passage] = field(default_factory=list)
    verdicts: list[Verdict] = field(default_factory=list)
    llm_calls: list[LLMCall] = field(default_factory=list)
    query: str = ""
    error: str | None = None

    @property
    def kept(self) -> list[Verdict]:
        return [v for v in self.verdicts if v.kept]

    @property
    def removed(self) -> list[Verdict]:
        return [v for v in self.verdicts if not v.kept]

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.llm_calls), Decimal(0))

    def result(self, risk: dict[str, Any] | None = None) -> dict[str, Any]:
        by_section: dict[str, list[dict[str, Any]]] = {k: [] for k, _ in SECTIONS}
        for v in self.kept:
            s = v.sentence
            by_section.setdefault(s.section, []).append(
                {"text": s.text, "facts": s.facts, "passages": [c.id for c in s.passages]}
            )
        cited_p = {c.id for v in self.kept for c in v.sentence.passages}
        return {
            "npi": self.npi,
            "label": LABEL,
            "disclaimer": DISCLAIMER,
            "sections": [
                {"key": k, "title": t, "sentences": by_section.get(k, [])}
                for k, t in SECTIONS
                if by_section.get(k)
            ],
            "facts": [f.to_dict() for f in self.facts],
            "passages": [p.to_dict() | {"cited": p.pid in cited_p} for p in self.passages],
            "removed": [v.to_dict() for v in self.removed],
            "stats": {
                "proposed": len(self.verdicts),
                "kept": len(self.kept),
                "removed": len(self.removed),
            },
            "retrieval_query": self.query,
            "llm_calls": [c.to_dict() for c in self.llm_calls],
            "cost_usd": float(self.cost_usd),
            "model_version": (risk or {}).get("model_version"),
            "data_year": (risk or {}).get("data_year"),
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }


def generate_brief(
    llm: LLM,
    data: ProviderData,
    search: Callable[[str], list[Passage]],
    *,
    max_tokens: int = 6000,
) -> BriefOutcome:
    out = BriefOutcome(npi=data.npi)
    if data.risk is None:
        raise ValueError("this provider has no score in the latest run; no brief")
    out.facts = build_facts(data)
    out.query = retrieval_query(data, out.facts)
    out.passages = search(out.query)
    try:
        result = llm.complete_json(
            purpose="brief",
            system=SYSTEM,
            user=user_prompt(out.facts, out.passages),
            schema=SCHEMA,
            max_tokens=max_tokens,
        )
    except LLMError as e:
        if e.call:
            out.llm_calls.append(e.call)
        raise
    out.llm_calls.append(result.call)
    sentences = [Sentence.from_llm(s) for s in result.data.get("sentences", [])]
    out.verdicts = check_brief(sentences, out.facts, out.passages)
    return out

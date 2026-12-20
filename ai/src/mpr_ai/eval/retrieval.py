"""Retrieval evaluations (no LLM needed).

Schema retrieval: for each "Ask the data" question, are the views it needs among the top k the
agent would send to the LLM? A question is covered at k when every view in `views` and at least
one of `views_any` (if given) is in the top k.

Guidance retrieval: for each case, is a relevant OIG document among the top k passages (after the
per-document cap, exactly what a brief receives)?
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from mpr_ai.ask.schema import SchemaIndex
from mpr_ai.embeddings import Embedder
from mpr_ai.eval.metrics import RetrievalScore, first_hit
from mpr_ai.rag.retrieve import MemoryIndex

DATA = Path(__file__).parent / "data"


def load_yaml(name: str) -> Any:
    return yaml.safe_load((DATA / name).read_text())


def covered(top: list[str], views: list[str], views_any: list[str]) -> bool:
    return all(v in top for v in views) and (not views_any or any(v in top for v in views_any))


@dataclass
class SchemaEval:
    ks: tuple[int, ...] = (1, 2, 3, 4, 5)
    n: int = 0
    covered_at: dict[int, int] = field(default_factory=dict)
    details: list[dict[str, Any]] = field(default_factory=list)

    def rate(self, k: int) -> float:
        return self.covered_at.get(k, 0) / self.n if self.n else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "questions": self.n,
            **{f"covered@{k}": round(self.rate(k), 3) for k in self.ks},
            "missed@5": [d["id"] for d in self.details if not d["covered@5"]],
        }


def run_schema_eval(index: SchemaIndex, questions: list[dict[str, Any]]) -> SchemaEval:
    out = SchemaEval()
    for q in questions:
        top = [v.name for v, _ in index.search(q["question"], k=max(out.ks))]
        views, views_any = list(q.get("views") or []), list(q.get("views_any") or [])
        out.n += 1
        row: dict[str, Any] = {"id": q["id"], "top": top}
        for k in out.ks:
            ok = covered(top[:k], views, views_any)
            out.covered_at[k] = out.covered_at.get(k, 0) + int(ok)
            row[f"covered@{k}"] = ok
        out.details.append(row)
    return out


def run_guidance_eval(
    index: MemoryIndex, embedder: Embedder, cases: list[dict[str, Any]]
) -> tuple[RetrievalScore, list[dict[str, Any]]]:
    score = RetrievalScore()
    details = []
    for c in cases:
        hits = index.search(embedder, c["query"])
        rank = first_hit([p.doc_id for p in hits], c["relevant"])
        score.add(c["id"], rank)
        details.append({"id": c["id"], "rank": rank, "top": [p.doc_id for p in hits]})
    return score, details

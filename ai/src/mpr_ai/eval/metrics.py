"""Retrieval metrics: recall@k (any relevant item among the first k) and mean reciprocal rank."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field


def first_hit(ranked: Sequence[str], relevant: Iterable[str]) -> int | None:
    """1-based rank of the first relevant item, or None."""
    rel = set(relevant)
    for i, item in enumerate(ranked, start=1):
        if item in rel:
            return i
    return None


@dataclass
class RetrievalScore:
    n: int = 0
    hits: dict[int, int] = field(default_factory=dict)  # k -> cases with a hit within k
    reciprocal_sum: float = 0.0
    misses: list[str] = field(default_factory=list)

    def add(self, case_id: str, rank: int | None, ks: Sequence[int] = (1, 3, 5)) -> None:
        self.n += 1
        for k in ks:
            self.hits[k] = self.hits.get(k, 0) + (1 if rank is not None and rank <= k else 0)
        if rank is None:
            self.misses.append(case_id)
        else:
            self.reciprocal_sum += 1.0 / rank

    def recall(self, k: int) -> float:
        return self.hits.get(k, 0) / self.n if self.n else 0.0

    @property
    def mrr(self) -> float:
        return self.reciprocal_sum / self.n if self.n else 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "cases": self.n,
            **{f"recall@{k}": round(self.recall(k), 3) for k in sorted(self.hits)},
            "mrr": round(self.mrr, 3),
            "misses": self.misses,
        }


def dedupe_keep_order(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

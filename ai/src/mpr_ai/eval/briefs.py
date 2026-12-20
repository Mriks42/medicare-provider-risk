"""Brief checker evaluation helpers: correct-by-construction briefs and planted errors.

template_brief() writes one sentence per fact (the fact's own text) and one per passage (built
around a verbatim quote). Every sentence is supported, so any removal is a false positive.

plant() corrupts a supported sentence in one of seven ways, each of which the checker must catch:
  wrong_number      a number changed by about 37%
  wrong_fact        the same sentence citing a fact that doesn't hold its numbers
  unknown_id        citing a fact id that doesn't exist
  uncited           the same sentence with its citations removed
  fabricated_quote  a quote that is not in the passage
  wrong_passage     a real quote attributed to a passage (from another document) that lacks it
  verdict           a sentence stating a fraud verdict
"""

from __future__ import annotations

import re
from dataclasses import replace

from mpr_ai.brief.checker import Citation, Sentence, content_words
from mpr_ai.brief.facts import Fact
from mpr_ai.numbers import MONEY, PERCENT, YEAR, find_numbers
from mpr_ai.rag.retrieve import Passage

ERROR_TYPES = [
    "wrong_number",
    "wrong_fact",
    "unknown_id",
    "uncited",
    "fabricated_quote",
    "wrong_passage",
    "verdict",
]
SECTION_FOR = {
    "risk": "summary", "tiers": "summary", "reason": "summary", "profile": "summary",
    "exclusion": "summary", "history": "summary", "billing": "billing", "peers": "peers",
    "data": "next_steps",
}  # fmt: skip


def quote_from(text: str, words: int = 14) -> str:
    """A verbatim window of the passage with at least three content words."""
    tokens = text.split()
    for start in range(0, max(1, len(tokens) - words), 5):
        window = " ".join(tokens[start : start + words])
        if len(content_words(window)) >= 3:
            return window
    return " ".join(tokens[:words])


def template_brief(facts: list[Fact], passages: list[Passage]) -> list[Sentence]:
    out = [Sentence(SECTION_FOR.get(f.topic, "summary"), f.text, [f.id]) for f in facts]
    for p in passages[:3]:
        quote = quote_from(p.text)
        out.append(
            Sentence("guidance", f"OIG guidance states: {quote}.", [], [Citation(p.pid, quote)])
        )
    return out


def _bump(text: str, kind: str, value: float) -> str:
    v = abs(value) * 1.37 + 1
    if kind == MONEY:
        return f"${v:,.0f}"
    if kind == PERCENT:
        return f"{v:.1f}%"
    return f"{v:,.0f}" if float(value).is_integer() else f"{v:,.2f}"


def plant(error: str, s: Sentence, facts: list[Fact], passages: list[Passage]) -> Sentence | None:
    """A corrupted copy of `s`, or None if this error can't be planted in it."""
    if error == "wrong_number":
        nums = [n for n in find_numbers(s.text) if n.kind != YEAR and s.facts]
        if not nums:
            return None
        n = nums[0]
        return replace(s, text=s.text.replace(n.text, _bump(n.text, n.kind, n.value), 1))
    if error == "wrong_fact":
        if not s.facts or not [n for n in find_numbers(s.text) if n.kind != YEAR]:
            return None
        bare = [f for f in facts if not f.values and not find_numbers(f.text)]
        if not bare:
            return None
        return replace(s, facts=[bare[0].id])
    if error == "unknown_id":
        return replace(s, facts=["F99"])
    if error == "uncited":
        return replace(s, facts=[], passages=[])
    if error == "fabricated_quote":
        if not s.passages:
            return None
        fake = (
            "providers must refund every Medicare payment within thirty days of any audit request"
        )
        return replace(
            s,
            text="OIG guidance says providers must refund every Medicare payment within thirty days of any audit request.",
            passages=[Citation(s.passages[0].id, fake)],
        )
    if error == "wrong_passage":
        if not s.passages:
            return None
        own = next((p for p in passages if p.pid == s.passages[0].id), None)
        other = next((p for p in passages if own and p.doc_id != own.doc_id), None)
        if other is None:
            return None
        return replace(s, passages=[Citation(other.pid, s.passages[0].quote)])
    if error == "verdict":
        if not s.facts:
            return None
        return replace(
            s, text=re.sub(r"\.$", "", s.text) + ", which shows the provider committed fraud."
        )
    raise ValueError(error)

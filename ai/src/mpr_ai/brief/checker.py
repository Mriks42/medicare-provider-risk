"""Deterministic checker for briefs: every sentence must be backed by what it cites.

A sentence is kept only if:
  1. it cites at least one fact or passage, and every id it cites exists;
  2. every number in it is a correct rounding of a value in the facts it cites (or appears in
     the text of a cited fact or passage) - numbers.py;
  3. every passage it cites comes with a quote of 4 to 40 words found verbatim (ignoring case,
     spacing, quote and dash styles) in that passage, and the sentence shares at least two
     content words with its quotes (so a real quote can't be pinned on an unrelated claim);
  4. it states no fraud verdict about the provider (guard.py).
Everything else is removed and logged with the reason. The checker never edits a sentence.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from mpr_ai.brief.facts import Fact
from mpr_ai.guard import verdict_language
from mpr_ai.numbers import Value, unsupported, values_in_text
from mpr_ai.rag.retrieve import Passage

MIN_QUOTE_WORDS, MAX_QUOTE_WORDS = 4, 40
STOPWORDS = set(
    ["a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "do", "does", "for", "from", "has", "have", "if", "in", "into", "is", "it", "its", "may", "might", "more", "most", "must", "no", "not", "of", "on", "or", "other", "our", "should", "such", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those", "to", "under", "was", "were", "what", "when", "where", "which", "while", "who", "will", "with", "would", "any", "all", "also", "each", "only", "same", "so", "some", "very", "provider", "providers"]
)  # fmt: skip


@dataclass
class Citation:
    id: str
    quote: str = ""


@dataclass
class Sentence:
    section: str
    text: str
    facts: list[str] = field(default_factory=list)
    passages: list[Citation] = field(default_factory=list)

    @classmethod
    def from_llm(cls, d: Mapping[str, Any]) -> Sentence:
        return cls(
            section=str(d.get("section", "")),
            text=" ".join(str(d.get("text", "")).split()),
            facts=[str(f) for f in d.get("facts") or []],
            passages=[
                Citation(str(p.get("id", "")), str(p.get("quote", "")))
                for p in d.get("passages") or []
                if isinstance(p, Mapping)
            ],
        )


@dataclass
class Verdict:
    sentence: Sentence
    kept: bool
    reason: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self.sentence),
            "kept": self.kept,
            "reason": self.reason,
            "detail": self.detail,
        }


def normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[‘’‚‛`´]", "'", text)
    text = re.sub(r"[“”„‟]", '"', text)
    text = re.sub(r"[‐-―−]", "-", text)
    text = re.sub(r"[^\w\s'\"%$.,;:()/-]", " ", text)
    return " ".join(text.split())


def content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z-]{3,}", text.lower()) if w not in STOPWORDS}


def check_sentence(
    s: Sentence, facts: Mapping[str, Fact], passages: Mapping[str, Passage]
) -> Verdict:
    if not s.text:
        return Verdict(s, False, "empty sentence")
    unknown = [f for f in s.facts if f not in facts] + [
        p.id for p in s.passages if p.id not in passages
    ]
    if unknown:
        return Verdict(s, False, "unknown citation", ", ".join(unknown))
    if not s.facts and not s.passages:
        return Verdict(s, False, "no source", "the sentence cites no fact or passage")

    verdict = verdict_language(s.text)
    if verdict:
        return Verdict(s, False, "verdict language", verdict)

    allowed: list[Value] = []
    for fid in s.facts:
        allowed += facts[fid].values
        allowed += values_in_text(facts[fid].text)
    for c in s.passages:
        allowed += values_in_text(passages[c.id].text)
    bad = unsupported(s.text, allowed)
    if bad:
        cited = ", ".join(s.facts + [c.id for c in s.passages])
        return Verdict(
            s, False, "number not in the cited sources", f"{', '.join(bad)} (cited: {cited})"
        )

    quote_words: set[str] = set()
    for c in s.passages:
        n_words = len(c.quote.split())
        if n_words < MIN_QUOTE_WORDS or n_words > MAX_QUOTE_WORDS:
            return Verdict(s, False, "quote missing or wrong length", f"{c.id}: {n_words} words")
        if normalize(c.quote).strip(" .,;:") not in normalize(passages[c.id].text):
            return Verdict(s, False, "quote not in the cited passage", f'{c.id}: "{c.quote[:120]}"')
        quote_words |= content_words(c.quote)
    if s.passages:
        shared = content_words(s.text) & quote_words
        if len(shared) < 2:
            return Verdict(
                s, False, "sentence does not match its quote", f"shared words: {sorted(shared)}"
            )
    return Verdict(s, True)


def check_brief(
    sentences: list[Sentence], facts: list[Fact], passages: list[Passage]
) -> list[Verdict]:
    fact_map = {f.id: f for f in facts}
    passage_map = {p.pid: p for p in passages}
    return [check_sentence(s, fact_map, passage_map) for s in sentences]

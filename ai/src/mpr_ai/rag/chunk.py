"""Split a document into passages for retrieval and citation.

Passages follow sentence boundaries: about TARGET_WORDS words each, with the last OVERLAP_WORDS
words of sentences repeated at the start of the next, so a fact that straddles a boundary is
still whole in one passage. Each passage keeps the page it starts on, for the citation link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mpr_ai.rag.extract import Page

TARGET_WORDS = 200
OVERLAP_WORDS = 40
MAX_SENTENCE_WORDS = 120  # longer runs (tables, lists without periods) are split by words
MIN_WORDS = 25  # a trailing scrap merges into the passage before it

SENTENCE_RE = re.compile(r"(?<=[.!?;:])\s+(?=[\"'“(\[]?[A-Z0-9§•])")


@dataclass(frozen=True)
class Chunk:
    ord: int
    page: int | None
    text: str

    @property
    def words(self) -> int:
        return len(self.text.split())


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        for s in SENTENCE_RE.split(para):
            words = s.split()
            for i in range(0, len(words), MAX_SENTENCE_WORDS):
                part = " ".join(words[i : i + MAX_SENTENCE_WORDS])
                if part:
                    out.append(part)
    return out


def chunk_pages(
    pages: list[Page], target_words: int = TARGET_WORDS, overlap_words: int = OVERLAP_WORDS
) -> list[Chunk]:
    units: list[tuple[int | None, str]] = [(p, s) for p, text in pages for s in sentences(text)]
    chunks: list[Chunk] = []
    current: list[tuple[int | None, str]] = []
    carried = 0  # leading sentences of `current` repeated from the previous passage
    count = 0

    def flush() -> None:
        chunks.append(Chunk(len(chunks), current[0][0], " ".join(s for _, s in current)))

    for unit in units:
        n = len(unit[1].split())
        if len(current) > carried and count + n > target_words:
            flush()
            # carry the tail sentences (up to overlap_words) into the next passage
            tail: list[tuple[int | None, str]] = []
            kept = 0
            for prev in reversed(current):
                w = len(prev[1].split())
                if kept + w > overlap_words:
                    break
                tail.insert(0, prev)
                kept += w
            current, carried, count = tail, len(tail), kept
        current.append(unit)
        count += n
    new = current[carried:]
    if new:
        new_words = sum(len(s.split()) for _, s in new)
        if chunks and new_words < MIN_WORDS:
            last = chunks.pop()
            extra = " ".join(s for _, s in new)
            chunks.append(Chunk(last.ord, last.page, f"{last.text} {extra}"))
        else:
            flush()
    return chunks

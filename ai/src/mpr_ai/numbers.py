"""Find the numbers in a sentence and check each against allowed values (deterministic).

Used by the brief checker (numbers vs the provider's computed facts) and the answer checker of
"Ask the data" (numbers vs the query result).

A shown number is supported when it is a correct rounding of an allowed value at the precision
shown: "$1.2 million" matches 1,234,567 (one decimal, in millions), "82%" matches -82.4 (a change;
signs are carried by words like "down"), "99th percentile" matches 99.6 (ordinals may round or
truncate), "13,000" matches 12,968 (trailing zeros of a number >= 1,000 are rounding). Money only
matches money, percentages only percentages; years match years and counts.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

SCALES = {
    "thousand": 1e3,
    "million": 1e6,
    "billion": 1e9,
    "k": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "b": 1e9,
    "bn": 1e9,
}
NUMBER_RE = re.compile(
    r"(?<![\w.$])"
    r"(?P<cur>\$\s?)?"
    r"(?P<sign>-|−)?"
    r"(?P<cur2>\$\s?)?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?"
    r"(?P<ord>st|nd|rd|th)?"
    r"(?:\s?(?P<pct>%|percent\b|per\s?cent\b))?"
    r"(?:\s?(?P<scale>thousand|million|billion|[kKmMbB]n?)(?![\w]))?"
)
RANGE_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(?:-|–|—|to)\s?(\d+(?:\.\d+)?)\s?(%|percent)")

MONEY, PERCENT, ORDINAL, YEAR, NUMBER, COUNT = (
    "money",
    "percent",
    "ordinal",
    "year",
    "number",
    "count",
)
COMPATIBLE = {
    MONEY: {MONEY},
    PERCENT: {PERCENT},
    ORDINAL: {NUMBER, COUNT},
    YEAR: {YEAR, NUMBER, COUNT},
    NUMBER: {NUMBER, COUNT, YEAR, PERCENT},
}


@dataclass(frozen=True)
class Shown:
    """A number as written in text."""

    text: str
    value: float  # signed and scaled
    kind: str
    tolerance: float  # half a unit of the last shown digit, in the value's units


@dataclass(frozen=True)
class Value:
    """An allowed value (a fact or a result cell)."""

    value: float
    kind: str = NUMBER


def find_numbers(text: str) -> list[Shown]:
    out: list[Shown] = []
    range_pct_starts = {m.start(1) for m in RANGE_PCT_RE.finditer(text)}
    for m in NUMBER_RE.finditer(text):
        cur = bool(m.group("cur") or m.group("cur2"))
        scale_word = (m.group("scale") or "").lower()
        if scale_word and len(scale_word) <= 2 and not cur:
            continue  # "1128B", "5K run": identifiers, not amounts
        digits = m.group("int").replace(",", "")
        dec = m.group("dec") or ""
        value = float(digits + dec)
        if m.group("sign"):
            value = -value
        scale = SCALES.get(scale_word, 1.0)
        decimals = len(dec) - 1 if dec else 0
        tolerance = 0.5 * 10 ** (-decimals) * scale
        if not dec and scale == 1.0 and abs(value) >= 1000:
            zeros = len(digits) - len(digits.rstrip("0"))
            tolerance = max(tolerance, 0.5 * 10**zeros) if zeros else tolerance
        if m.group("pct") or m.start() in range_pct_starts:
            kind = PERCENT
        elif cur:
            kind = MONEY
        elif m.group("ord"):
            kind = ORDINAL
        elif not dec and "," not in m.group("int") and scale == 1.0 and 1900 <= value <= 2099:
            kind = YEAR
        else:
            kind = NUMBER
        out.append(Shown(m.group(0).strip(), value * scale, kind, tolerance))
    return out


def _matches(shown: Shown, allowed: Value) -> bool:
    if allowed.kind not in COMPATIBLE[shown.kind]:
        return False
    if not math.isfinite(allowed.value):
        return False
    if shown.kind == YEAR and allowed.kind == YEAR:
        return shown.value == allowed.value
    s, v = abs(shown.value), abs(allowed.value)
    if abs(s - v) <= shown.tolerance * (1 + 1e-9) + 1e-9:
        return True
    return shown.kind == ORDINAL and s == math.floor(v)


def supported(shown: Shown, allowed: Iterable[Value]) -> bool:
    return any(_matches(shown, a) for a in allowed)


def values_in_text(text: str) -> list[Value]:
    """Numbers written in an allowed text (a fact's sentence, a guidance passage) are allowed as
    written."""
    out = []
    for n in find_numbers(text):
        kind = COUNT if n.kind in (ORDINAL, NUMBER) else n.kind
        out.append(Value(n.value, kind))
    return out


def unsupported(text: str, allowed: Iterable[Value]) -> list[str]:
    """The numbers in `text` that no allowed value supports (empty = all supported)."""
    pool = list(allowed)
    return [n.text for n in find_numbers(text) if not supported(n, pool)]


SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_END_RE.split(text.strip()) if s.strip()]

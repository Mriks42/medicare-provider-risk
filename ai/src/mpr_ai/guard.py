"""Language the AI may not use about a provider: the tool ranks, it never finds fraud.

A sentence that states or implies a fraud verdict about the provider is removed (and logged), the
same way as a sentence with an unsupported number. Describing what OIG guidance calls fraud is
fine ("OIG warns that paying for referrals can violate the anti-kickback statute").
"""

from __future__ import annotations

import re

ALWAYS = re.compile(
    r"\b(?:is|was|are|were)\s+guilty\b"
    r"|\bcommit(?:ted|ting|s)?\s+(?:health[\s-]?care\s+)?fraud\b"
    r"|\bengag(?:ed|ing|es)\s+in\s+(?:health[\s-]?care\s+)?fraud\b"
    r"|\bdefraud(?:ed|ing|s)?\b"
    r"|\bfraudster\b"
    r"|\b(?:evidence|proof)\s+of\s+(?:fraud|wrongdoing)\b"
    r"|\b(?:proves|confirms|establishes)\s+(?:that\s+)?(?:the\s+|this\s+)?(?:provider|fraud)\b",
    re.IGNORECASE,
)
ABOUT_PROVIDER = re.compile(
    r"\b(?:this|the)\s+provider\b[^.;]{0,80}\b(?:fraudulent(?:ly)?|is\s+(?:a\s+)?fraud|criminal)\b"
    r"|\b(?:fraudulent(?:ly)?)\b[^.;]{0,40}\b(?:by|from)\s+(?:this|the)\s+provider\b",
    re.IGNORECASE,
)


def verdict_language(sentence: str) -> str | None:
    """The offending phrase, or None if the sentence is acceptable."""
    m = ALWAYS.search(sentence) or ABOUT_PROVIDER.search(sentence)
    return m.group(0) if m else None

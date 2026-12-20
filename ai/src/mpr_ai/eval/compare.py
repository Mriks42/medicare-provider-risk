"""Does the agent's result answer the question the way the reference query does? (exact match)

Rules (also in ask_questions.yaml):
  - same number of rows;
  - every reference column is matched by a column of the agent's result with the same values:
    numbers within 0.1% or 0.006 (so rounding to cents passes, a wrong filter doesn't), text
    case-insensitive, dates as ISO text;
  - unordered questions compare whole rows as multisets (a state paired with the wrong count
    fails); ordered questions compare row by row;
  - extra columns in the agent's result are allowed (e.g. a label next to the number).
"""

from __future__ import annotations

import itertools
import math
from typing import Any

Row = list[Any]


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return None


def same(a: Any, b: Any) -> bool:
    """`a` from the agent, `b` from the reference."""
    if a is None or b is None:
        return a is None and b is None
    if isinstance(b, bool) or isinstance(a, bool):
        return str(a).lower() == str(b).lower()
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        if math.isnan(na) or math.isnan(nb):
            return math.isnan(na) and math.isnan(nb)
        return abs(na - nb) <= max(0.006, 1e-3 * abs(nb))
    return str(a).strip().casefold() == str(b).strip().casefold()


def _sort_key(v: Any) -> tuple[int, Any]:
    n = _num(v)
    if v is None:
        return (0, "")
    if n is not None:
        return (1, round(n, 2))
    return (2, str(v).strip().casefold())


def _column(rows: list[Row], j: int) -> list[Any]:
    return [r[j] for r in rows]


def _columns_match(got: list[Any], exp: list[Any], ordered: bool) -> bool:
    if not ordered:
        got, exp = sorted(got, key=_sort_key), sorted(exp, key=_sort_key)
    return all(same(a, b) for a, b in zip(got, exp, strict=True))


def match(
    exp_cols: list[str],
    exp_rows: list[Row],
    got_cols: list[str],
    got_rows: list[Row],
    *,
    ordered: bool,
) -> tuple[bool, str]:
    if len(got_rows) != len(exp_rows):
        return False, f"{len(got_rows)} rows instead of {len(exp_rows)}"
    if not exp_rows:
        return True, "both empty"
    # candidate agent columns for each reference column (values match as a column)
    candidates: list[list[int]] = []
    for j in range(len(exp_cols)):
        exp = _column(exp_rows, j)
        ks = [k for k in range(len(got_cols)) if _columns_match(_column(got_rows, k), exp, ordered)]
        if not ks:
            return False, f"no column matches reference column {j + 1} ({exp_cols[j]})"
        candidates.append(ks)
    # whole rows must line up under one assignment of columns
    for assignment in itertools.product(*candidates):
        got = [[r[k] for k in assignment] for r in got_rows]
        exp = [list(r) for r in exp_rows]
        if not ordered:
            got = sorted(got, key=lambda r: [_sort_key(v) for v in r])
            exp = sorted(exp, key=lambda r: [_sort_key(v) for v in r])
        if all(
            same(a, b) for ga, ea in zip(got, exp, strict=True) for a, b in zip(ga, ea, strict=True)
        ):
            return True, "match"
    return False, "columns match one by one but not as rows"

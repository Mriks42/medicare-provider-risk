"""Pick a chart for a result table from its shape (deterministic, no LLM).

line: a year column plus 1-3 numeric columns, 2-60 rows (trends)
bar:  one text column plus a numeric column, 2-30 rows (rankings, breakdowns)
none: anything else (the table alone)
Rank columns are never plotted (rank 1 = riskiest: longer bars would mean less risk).
"""

from __future__ import annotations

from typing import Any


def _numeric(rows: list[list[Any]], i: int) -> bool:
    values = [r[i] for r in rows if r[i] is not None]
    return bool(values) and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in values
    )


def _yearish(name: str, rows: list[list[Any]], i: int) -> bool:
    values = [r[i] for r in rows if r[i] is not None]
    in_range = bool(values) and all(isinstance(v, int) and 1990 <= v <= 2100 for v in values)
    return in_range and ("year" in name.lower() or len(set(values)) == len(values))


def _plottable(name: str) -> bool:
    """Ranks are not plotted: rank 1 is the riskiest, so a longer bar would mean less risk."""
    return "rank" not in name.lower()


def chart_spec(columns: list[str], rows: list[list[Any]]) -> dict[str, Any] | None:
    if len(columns) < 2 or not 2 <= len(rows) <= 60:
        return None
    for i, name in enumerate(columns):
        if _yearish(name, rows, i):
            ys = [
                c for j, c in enumerate(columns) if j != i and _numeric(rows, j) and _plottable(c)
            ][:3]
            if ys:
                return {"type": "line", "x": name, "y": ys}
    if len(rows) > 30:
        return None
    text_cols = [c for j, c in enumerate(columns) if not _numeric(rows, j)]
    num_cols = [c for j, c in enumerate(columns) if _numeric(rows, j) and _plottable(c)]
    if text_cols and num_cols:
        return {"type": "bar", "x": text_cols[0], "y": num_cols[:1]}
    return None

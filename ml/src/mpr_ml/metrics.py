"""Ranking metrics for a rare outcome: precision/recall at the top of the list, PR-AUC, lift.

Investigators work down a ranked list, so the question is "how many of the top k were later
excluded for fraud", not accuracy. Everything here takes the FULL evaluation year (never
downsampled), as a 0/1 label array and a score array where higher means riskier.

Confidence intervals use a Poisson bootstrap: each row gets a Poisson(1) weight per replicate,
which approximates resampling rows with replacement but keeps one sort of the scores, so 500
replicates over 1.26 M rows take seconds.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


def _order(scores: npt.ArrayLike) -> npt.NDArray[np.intp]:
    s = np.asarray(scores, dtype=np.float64)
    s = np.where(np.isnan(s), -np.inf, s)  # unscored rows go to the bottom
    return np.argsort(-s, kind="stable")


def top_k_sizes(n: int) -> dict[str, int]:
    """The list sizes an investigator would review: top 100, top 500 and top 1%."""
    return {"top_100": min(100, n), "top_500": min(500, n), "top_1pct": max(1, round(n * 0.01))}


def average_precision(y_sorted: FloatArray, w_sorted: FloatArray | None = None) -> float:
    """PR-AUC as average precision over a list already sorted by score (optionally weighted)."""
    w = np.ones_like(y_sorted) if w_sorted is None else w_sorted
    tp = np.cumsum(y_sorted * w)
    seen = np.cumsum(w)
    total_pos = tp[-1] if len(tp) else 0.0
    if total_pos <= 0:
        return float("nan")
    precision = np.divide(tp, seen, out=np.zeros_like(tp), where=seen > 0)
    return float(np.sum(precision * y_sorted * w) / total_pos)


@dataclass
class RankingReport:
    n: int
    positives: int
    base_rate: float
    pr_auc: float
    pr_auc_ci: tuple[float, float]
    at_k: dict[str, dict[str, float]]

    def rows(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for name, m in self.at_k.items():
            out.append({"list": name, **m})
        return out


def ranking_report(
    labels: npt.ArrayLike,
    scores: npt.ArrayLike,
    *,
    n_boot: int = 500,
    seed: int = 7,
) -> RankingReport:
    y = np.asarray(labels, dtype=np.float64)
    order = _order(scores)
    ys = y[order]
    n = len(ys)
    positives = int(ys.sum())
    base = positives / n if n else float("nan")
    ks = top_k_sizes(n)

    rng = np.random.default_rng(seed)
    boot_ap = np.empty(n_boot)
    boot_prec = {k: np.empty(n_boot) for k in ks}
    for b in range(n_boot):
        w = rng.poisson(1.0, size=n).astype(np.float64)
        boot_ap[b] = average_precision(ys, w)
        for name, k in ks.items():
            wk = w[:k]
            boot_prec[name][b] = (ys[:k] * wk).sum() / wk.sum() if wk.sum() else np.nan

    at_k: dict[str, dict[str, float]] = {}
    for name, k in ks.items():
        hits = float(ys[:k].sum())
        precision = hits / k
        lo, hi = np.nanpercentile(boot_prec[name], [2.5, 97.5])
        at_k[name] = {
            "k": k,
            "hits": hits,
            "precision": precision,
            "precision_ci_low": float(lo),
            "precision_ci_high": float(hi),
            "recall": hits / positives if positives else float("nan"),
            "lift": precision / base if base else float("nan"),
        }
    lo, hi = np.nanpercentile(boot_ap, [2.5, 97.5])
    return RankingReport(
        n=n,
        positives=positives,
        base_rate=base,
        pr_auc=average_precision(ys),
        pr_auc_ci=(float(lo), float(hi)),
        at_k=at_k,
    )


def flagged_mask(scores: npt.ArrayLike, share: float = 0.01) -> npt.NDArray[np.bool_]:
    """True for the top `share` of rows by score (the 'flagged' list)."""
    order = _order(scores)
    k = max(1, round(len(order) * share))
    mask = np.zeros(len(order), dtype=bool)
    mask[order[:k]] = True
    return mask


def group_report(
    labels: npt.ArrayLike,
    scores: npt.ArrayLike,
    groups: Sequence[object],
    *,
    share: float = 0.01,
    min_rows: int = 1,
) -> list[dict[str, object]]:
    """Fairness slice: per group, how often it is flagged (top share) and how often flags are right.

    flag_rate      share of the group's provider-years in the flagged list
    precision      of the group's flagged rows, the share later excluded for fraud
    recall         of the group's positives, the share flagged
    """
    import pandas as pd

    y = np.asarray(labels, dtype=np.float64)
    flagged = flagged_mask(scores, share)
    df = pd.DataFrame(
        {
            "g": pd.Series(list(groups), dtype="object").fillna("unknown").astype(str).to_numpy(),
            "y": y,
            "flag": flagged.astype(np.float64),
            "hit": y * flagged,
        }
    )
    agg = df.groupby("g", sort=False).agg(
        rows=("y", "size"), positives=("y", "sum"), flagged=("flag", "sum"), hits=("hit", "sum")
    )
    agg = agg[agg["rows"] >= min_rows].sort_values("rows", ascending=False)
    out: list[dict[str, object]] = []
    for group, r in agg.iterrows():
        out.append(
            {
                "group": group,
                "rows": int(r["rows"]),
                "positives": int(r["positives"]),
                "flagged": int(r["flagged"]),
                "flag_rate": float(r["flagged"] / r["rows"]),
                "precision": float(r["hits"] / r["flagged"]) if r["flagged"] else float("nan"),
                "recall": float(r["hits"] / r["positives"]) if r["positives"] else float("nan"),
            }
        )
    return out

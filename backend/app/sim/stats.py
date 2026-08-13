"""Statistical aggregation of Monte Carlo output.

Terminology note: we report `uncertainty` = 2 x standard error of the mean.
That quantifies MONTE CARLO SAMPLING ERROR ONLY -- how much the reported mean
would wobble if we re-ran the same model with different random draws.  It says
nothing about whether the model itself is right.  The word "confidence" is
deliberately avoided throughout the product.
"""

from __future__ import annotations

from typing import Any

import numpy as np

PERCENTILES = (5, 10, 25, 50, 75, 90, 95)


def metric_stats(values: np.ndarray) -> dict[str, float]:
    v = np.asarray(values, dtype=np.float64)
    n = max(v.size, 1)
    std = float(v.std(ddof=1)) if v.size > 1 else 0.0
    p = np.percentile(v, PERCENTILES)
    return {
        "mean": float(v.mean()),
        "median": float(p[3]),
        "std": std,
        "min": float(v.min()),
        "max": float(v.max()),
        "p5": float(p[0]),
        "p10": float(p[1]),
        "p25": float(p[2]),
        "p75": float(p[4]),
        "p90": float(p[5]),
        "p95": float(p[6]),
        # 2 x SEM: Monte Carlo sampling error, not a confidence interval.
        "uncertainty": float(2.0 * std / np.sqrt(n)),
    }


def histogram(values: np.ndarray, bins: int = 40) -> dict[str, Any]:
    v = np.asarray(values, dtype=np.float64)
    if v.size == 0:
        return {"edges": [], "counts": []}
    lo, hi = float(v.min()), float(v.max())
    if hi - lo < 1e-9:
        hi = lo + 1.0
    counts, edges = np.histogram(v, bins=bins, range=(lo, hi))
    return {
        "edges": [round(float(e), 4) for e in edges],
        "counts": [int(c) for c in counts],
    }


def probability_of_loss(profit: np.ndarray) -> float:
    v = np.asarray(profit)
    return float((v < 0).mean()) if v.size else 0.0


def paired_probability_of_improvement(
    proposed: np.ndarray, baseline: np.ndarray, lower_is_better: bool = False
) -> float:
    """Share of PAIRED futures in which the proposal wins.

    Both scenarios are simulated under common random numbers, so run *i* of
    each faced the same demand regime, fuel price and disruptions.  Comparing
    them run-by-run removes most of the sampling noise from the answer.
    """
    a = np.asarray(proposed, dtype=np.float64)
    b = np.asarray(baseline, dtype=np.float64)
    n = min(a.size, b.size)
    if n == 0:
        return 0.0
    a, b = a[:n], b[:n]
    return float((a < b).mean()) if lower_is_better else float((a > b).mean())

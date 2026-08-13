"""The verdict: "should I do this?"

The answer is computed from measured simulation output by a fixed, published
decision rule.  No language model is involved and nothing is asserted that the
runs did not show.  The rule itself is returned with the verdict so a user can
audit why they were told what they were told.

The rule, in full:

  Let d[i] = profit(proposed, future i) - profit(current, future i), over paired
  futures generated with common random numbers.

  significant       |mean(d)| > 2 x standard error of mean(d)
  p_improve         share of futures where d[i] > 0
  downside          10th percentile of d

  not significant                                 -> too close to call
  mean(d) > 0 and p_improve >= 0.85 and p10 >= 0   -> favourable
  mean(d) > 0 and p_improve >= 0.65                -> likely favourable
  mean(d) > 0                                      -> mixed
  mean(d) < 0 and p_improve <= 0.15 and p90 <= 0   -> unfavourable
  mean(d) < 0 and p_improve <= 0.35                -> likely unfavourable
  otherwise                                        -> mixed
"""

from __future__ import annotations

from typing import Any

import numpy as np

RULE_TEXT = (
    "Verdict rule: the paired profit difference d = proposed - current is measured "
    "across futures simulated under identical random conditions. A difference is only "
    "called a difference when its mean exceeds twice its standard error (Monte Carlo "
    "sampling error). The label then depends on how often the proposal wins "
    "(share of paired futures) and on the 10th-percentile downside."
)

LABELS = {
    "favourable": ("Yes - the simulation supports doing this", "good"),
    "likely_favourable": ("Probably yes, but there is real downside", "good"),
    "mixed": ("Mixed - it depends on conditions you should decide about", "warn"),
    "too_close_to_call": ("Too close to call - the simulation cannot separate them", "warn"),
    "likely_unfavourable": ("Probably not", "bad"),
    "unfavourable": ("No - the simulation does not support doing this", "bad"),
}

CAPEX_NOTE = (
    "Foresight models operating economics only. One-off capital spend (fit-out, "
    "deposits, racking, vehicle purchase, deployment) is NOT included in these "
    "figures - compare the annual gain against your capital cost separately."
)


def _stats(delta: np.ndarray) -> dict[str, float]:
    d = np.asarray(delta, dtype=np.float64)
    n = max(d.size, 1)
    std = float(d.std(ddof=1)) if d.size > 1 else 0.0
    return {
        "mean": float(d.mean()) if d.size else 0.0,
        "median": float(np.median(d)) if d.size else 0.0,
        "p10": float(np.percentile(d, 10)) if d.size else 0.0,
        "p90": float(np.percentile(d, 90)) if d.size else 0.0,
        "std": std,
        "uncertainty": float(2.0 * std / np.sqrt(n)),
        "p_improve": float((d > 0).mean()) if d.size else 0.0,
        "runs": int(d.size),
    }


def classify(profit_delta: np.ndarray) -> tuple[str, dict[str, float]]:
    s = _stats(profit_delta)
    mean, unc, p_imp, p10, p90 = (
        s["mean"],
        s["uncertainty"],
        s["p_improve"],
        s["p10"],
        s["p90"],
    )

    if abs(mean) <= unc:
        return "too_close_to_call", s
    if mean > 0:
        if p_imp >= 0.85 and p10 >= 0:
            return "favourable", s
        if p_imp >= 0.65:
            return "likely_favourable", s
        return "mixed", s
    if p_imp <= 0.15 and p90 <= 0:
        return "unfavourable", s
    if p_imp <= 0.35:
        return "likely_unfavourable", s
    return "mixed", s


def _money(value: float, currency: str) -> str:
    symbol = {"BDT": "Tk", "USD": "$", "EUR": "EUR ", "GBP": "GBP "}.get(currency, f"{currency} ")
    a = abs(value)
    sign = "-" if value < 0 else ""
    if a >= 1_000_000_000:
        return f"{sign}{symbol}{a / 1_000_000_000:.2f}B"
    if a >= 1_000_000:
        return f"{sign}{symbol}{a / 1_000_000:.2f}M"
    if a >= 1_000:
        return f"{sign}{symbol}{a / 1_000:.0f}K"
    return f"{sign}{symbol}{a:,.0f}"


def build_verdict(
    *,
    question: str,
    title: str,
    profit_delta: np.ndarray,
    comparison_rows: list[dict[str, Any]],
    currency: str,
    readiness: dict[str, Any] | None = None,
    assumption_classes: dict[str, int] | None = None,
    risk_warnings: list[dict[str, Any]] | None = None,
    involves_capex: bool = False,
    decision_kind: str = "network_change",
) -> dict[str, Any]:
    """Compose the decision answer from measured results only."""
    label, s = classify(profit_delta)
    answer, tone = LABELS[label]
    by_metric = {r["metric"]: r for r in comparison_rows}

    profit_row = by_metric.get("profit", {})
    cost_row = by_metric.get("total_cost", {})

    if decision_kind == "external_shock":
        # The user is not choosing this - they are exposed to it.
        headline = (
            f"If this happens, annual profit moves by {s['mean'] / 1:,.0f} on average"
            if not profit_row
            else (
                f"If this happens, annual profit moves "
                f"{profit_row.get('delta_pct', 0.0):+.1f}% "
                f"({_money(profit_row.get('delta', 0.0), currency)}) versus today, and "
                f"annual cost moves {cost_row.get('delta_pct', 0.0):+.1f}%."
            )
        )
        answer = "This is an exposure, not a choice - the question is how you respond"
        tone = "warn" if s["mean"] < 0 else "good"
    else:
        direction = "improves" if s["mean"] > 0 else "reduces"
        headline = (
            f"{title or 'This decision'} {direction} expected annual profit by "
            f"{_money(abs(s['mean']), currency)} "
            f"({profit_row.get('delta_pct', 0.0):+.1f}%), and wins in "
            f"{s['p_improve'] * 100:.0f}% of {s['runs']:,} paired futures."
        )
        if label == "too_close_to_call":
            headline = (
                f"The measured difference ({_money(s['mean'], currency)} of annual profit) is "
                f"inside the Monte Carlo sampling error of "
                f"±{_money(s['uncertainty'], currency)}, so this simulation cannot tell the two "
                f"apart. Treat them as equivalent on profit and decide on the other metrics."
            )

    reasons: list[dict[str, Any]] = []
    for metric in (
        "profit",
        "total_cost",
        "average_delivery_time",
        "late_delivery_rate",
        "stockout_rate",
        "service_level",
        "vehicle_utilization",
    ):
        row = by_metric.get(metric)
        if not row or abs(row.get("delta_pct", 0.0)) < 0.05:
            continue
        reasons.append(
            {
                "metric": metric,
                "text": (
                    f"{metric.replace('_', ' ').capitalize()} moves "
                    f"{row['delta_pct']:+.1f}% ({row['baseline']:.4g} to {row['proposed']:.4g})"
                ),
                "improved": bool(row.get("improved")),
                "probability_of_improvement": row.get("probability_of_improvement"),
            }
        )

    cautions: list[str] = []
    if involves_capex:
        cautions.append(CAPEX_NOTE)
    if s["p10"] < 0 and s["mean"] > 0:
        cautions.append(
            f"In the worst 10% of futures this decision is {_money(abs(s['p10']), currency)} "
            f"per year WORSE than doing nothing."
        )
    if s["p90"] > 0 and s["mean"] < 0:
        cautions.append(
            f"In the best 10% of futures it is still {_money(s['p90'], currency)} per year better, "
            f"so the case is not uniformly negative."
        )
    if readiness:
        assumed = float(readiness.get("assumed_pct") or 0.0)
        missing = float(readiness.get("missing_pct") or 0.0)
        if assumed >= 20.0:
            cautions.append(
                f"{assumed:.0f}% of the model inputs are engine defaults rather than your own "
                f"data. Correct the material ones before acting on this."
            )
        if missing > 0:
            cautions.append(f"{missing:.0f}% of required inputs are missing from your data.")
    if assumption_classes:
        n_assumed = assumption_classes.get("assumed", 0)
        if n_assumed:
            cautions.append(
                f"{n_assumed} assumption(s) in this decision were filled with defaults; the "
                f"sensitivity section shows which of them actually change the answer."
            )
    for warning in (risk_warnings or [])[:3]:
        share = float(warning.get("share_of_runs") or 0.0)
        if share >= 0.05:
            cautions.append(f"{warning.get('title')}: {warning.get('detail')}")

    return {
        "label": label,
        "answer": answer,
        "tone": tone,
        "headline": headline,
        "question": question,
        "reasons": reasons,
        "cautions": cautions,
        "rule": RULE_TEXT,
        "profit_delta": {
            "mean": round(s["mean"], 2),
            "median": round(s["median"], 2),
            "p10": round(s["p10"], 2),
            "p90": round(s["p90"], 2),
            "uncertainty": round(s["uncertainty"], 2),
            "probability_of_improvement": round(s["p_improve"], 4),
            "runs": s["runs"],
        },
        "significant": bool(abs(s["mean"]) > s["uncertainty"]),
    }

"""Risk analysis: "what could go wrong?"

Every statement produced here is derived from the simulated runs themselves.
Nothing is asserted that was not observed in the Monte Carlo output, and every
finding carries the share of futures in which it actually occurred.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from app.sim.montecarlo import MonteCarloResult

DRIVER_LABELS: dict[str, tuple[str, str]] = {
    "driver_demand_level": ("Demand level", "x"),
    "driver_fuel_index": ("Fuel price", "x"),
    "driver_traffic_index": ("Traffic / road speed", "x"),
    "driver_lead_time": ("Supplier lead time", "days"),
}


def driver_sensitivity(mc: MonteCarloResult, metric: str = "profit") -> list[dict[str, Any]]:
    """How much each stochastic driver moves the outcome (tornado chart).

    Runs are bucketed into quintiles of each driver, and we report the spread
    of the mean outcome between the lowest and highest bucket.
    """
    target = mc.metrics[metric]
    out: list[dict[str, Any]] = []

    for key, (label, unit) in DRIVER_LABELS.items():
        d = mc.metrics.get(key)
        if d is None or d.size == 0 or float(d.std()) < 1e-12:
            continue
        edges = np.percentile(d, [0, 20, 40, 60, 80, 100])
        buckets: list[dict[str, Any]] = []
        for i in range(5):
            lo, hi = edges[i], edges[i + 1]
            sel = (d >= lo) & (d <= hi) if i == 4 else (d >= lo) & (d < hi)
            if sel.sum() < 3:
                continue
            buckets.append(
                {
                    "range_low": round(float(lo), 4),
                    "range_high": round(float(hi), 4),
                    "mean_outcome": round(float(target[sel].mean()), 2),
                    "share_of_runs": round(float(sel.mean()), 4),
                }
            )
        if len(buckets) < 2:
            continue
        values = [b["mean_outcome"] for b in buckets]
        out.append(
            {
                "driver": key,
                "label": label,
                "unit": unit,
                "low_bucket_outcome": values[0],
                "high_bucket_outcome": values[-1],
                "impact": round(abs(max(values) - min(values)), 2),
                "direction": "increases" if values[-1] > values[0] else "decreases",
                "buckets": buckets,
            }
        )

    out.sort(key=lambda r: -r["impact"])
    return out


def disruption_profile(mc: MonteCarloResult) -> dict[str, Any] | None:
    """What actually happens in the futures where a supplier disruption hits."""
    flag = mc.metrics.get("driver_disruption")
    if flag is None or flag.size == 0:
        return None
    hit = flag > 0.5
    if hit.sum() < 5 or (~hit).sum() < 5:
        return None

    first = mc.metrics["first_stockout_day"]
    had_stockout = hit & (first >= 0)
    profit = mc.metrics["profit"]

    return {
        "share_of_runs": round(float(hit.mean()), 4),
        "mean_profit_disrupted": round(float(profit[hit].mean()), 2),
        "mean_profit_normal": round(float(profit[~hit].mean()), 2),
        "profit_impact": round(float(profit[~hit].mean() - profit[hit].mean()), 2),
        "stockout_share_when_disrupted": round(float(had_stockout.sum() / max(hit.sum(), 1)), 4),
        "mean_days_to_first_stockout": (
            round(float(first[had_stockout].mean()), 1) if had_stockout.any() else None
        ),
        "mean_service_level_disrupted": round(float(mc.metrics["service_level"][hit].mean()), 4),
        "mean_service_level_normal": round(
            float(mc.metrics["service_level"][~hit].mean()), 4
        ),
    }


def worst_decile_profile(mc: MonteCarloResult) -> dict[str, Any]:
    """Describe the worst 10% of futures: what was different about them?"""
    profit = mc.metrics["profit"]
    n = profit.size
    k = max(int(n * 0.1), 1)
    worst = np.argsort(profit)[:k]
    rest = np.argsort(profit)[k:]

    def _cmp(key: str) -> dict[str, float] | None:
        v = mc.metrics.get(key)
        if v is None or v.size == 0:
            return None
        return {
            "in_worst": round(float(v[worst].mean()), 4),
            "in_rest": round(float(v[rest].mean()), 4) if rest.size else 0.0,
        }

    conditions = {}
    for key, (label, _unit) in DRIVER_LABELS.items():
        c = _cmp(key)
        if c is not None:
            conditions[label] = c

    disruption = mc.metrics.get("driver_disruption")
    return {
        "runs": int(k),
        "share": round(float(k / max(n, 1)), 4),
        "mean_profit": round(float(profit[worst].mean()), 2),
        "mean_profit_overall": round(float(profit.mean()), 2),
        "worst_profit": round(float(profit.min()), 2),
        "mean_service_level": round(float(mc.metrics["service_level"][worst].mean()), 4),
        "mean_late_rate": round(float(mc.metrics["late_delivery_rate"][worst].mean()), 4),
        "disruption_share": (
            round(float((disruption[worst] > 0.5).mean()), 4) if disruption is not None else 0.0
        ),
        "conditions": conditions,
    }


def threshold_findings(
    proposed: MonteCarloResult, baseline: MonteCarloResult | None
) -> list[dict[str, Any]]:
    """Find driver levels at which the decision stops paying off.

    Scans demand and fuel quantiles for the point where the proposal's median
    profit falls below the baseline's (or below zero when there is no
    baseline), and reports how often that region was actually visited.
    """
    findings: list[dict[str, Any]] = []
    profit = proposed.metrics["profit"]

    for key, (label, _unit) in DRIVER_LABELS.items():
        d = proposed.metrics.get(key)
        if d is None or d.size == 0 or float(d.std()) < 1e-12:
            continue

        qs = np.arange(5, 100, 5)
        edges = np.percentile(d, qs)
        crossing: float | None = None
        crossing_share = 0.0
        crossing_profit = 0.0

        for q, edge in zip(qs, edges, strict=False):
            sel = d <= edge
            if sel.sum() < 10:
                continue
            med = float(np.median(profit[sel]))
            ref = (
                float(np.median(baseline.metrics["profit"][: profit.size][sel]))
                if baseline is not None and baseline.metrics["profit"].size >= profit.size
                else 0.0
            )
            if med < ref:
                crossing = float(edge)
                crossing_share = float(sel.mean())
                crossing_profit = med
            else:
                break

        if crossing is not None and crossing_share > 0.005:
            findings.append(
                {
                    "driver": key,
                    "label": label,
                    "threshold": round(crossing, 4),
                    "share_of_runs": round(crossing_share, 4),
                    "median_profit_below_threshold": round(crossing_profit, 2),
                    "comparison": "baseline" if baseline is not None else "break-even",
                }
            )

    return findings


def capacity_warnings(mc: MonteCarloResult) -> list[dict[str, Any]]:
    """Structural strain visible in the simulated results."""
    out: list[dict[str, Any]] = []

    veh = mc.metrics["vehicle_utilization"]
    if veh.size:
        share_tight = float((veh > 0.9).mean())
        if share_tight > 0.02:
            out.append(
                {
                    "kind": "fleet",
                    "title": "Fleet runs out of headroom",
                    "detail": (
                        f"Vehicle utilisation exceeds 90% in "
                        f"{share_tight * 100:.1f}% of simulated futures "
                        f"(mean {veh.mean() * 100:.0f}%)."
                    ),
                    "share_of_runs": round(share_tight, 4),
                }
            )

    stockout = mc.metrics["stockout_rate"]
    if stockout.size:
        share_bad = float((stockout > 0.02).mean())
        if share_bad > 0.02:
            out.append(
                {
                    "kind": "inventory",
                    "title": "Demand goes unfilled from stock",
                    "detail": (
                        f"More than 2% of demand is lost to stockouts in "
                        f"{share_bad * 100:.1f}% of futures "
                        f"(mean loss {stockout.mean() * 100:.2f}%)."
                    ),
                    "share_of_runs": round(share_bad, 4),
                }
            )

    late = mc.metrics["late_delivery_rate"]
    if late.size:
        share_late = float((late > 0.15).mean())
        if share_late > 0.02:
            out.append(
                {
                    "kind": "service",
                    "title": "Late deliveries spike",
                    "detail": (
                        f"More than 15% of deliveries arrive late in "
                        f"{share_late * 100:.1f}% of futures "
                        f"(mean {late.mean() * 100:.1f}%)."
                    ),
                    "share_of_runs": round(share_late, 4),
                }
            )

    profit = mc.metrics["profit"]
    loss_share = float((profit < 0).mean())
    if loss_share > 0.0:
        out.append(
            {
                "kind": "financial",
                "title": "Loss-making futures",
                "detail": (
                    f"The network loses money in {loss_share * 100:.1f}% of "
                    f"simulated futures."
                ),
                "share_of_runs": round(loss_share, 4),
            }
        )

    return out


def build_risk_report(
    proposed: MonteCarloResult, baseline: MonteCarloResult | None = None
) -> dict[str, Any]:
    return {
        "drivers": driver_sensitivity(proposed, "profit"),
        "cost_drivers": driver_sensitivity(proposed, "total_cost"),
        "disruption": disruption_profile(proposed),
        "worst_decile": worst_decile_profile(proposed),
        "thresholds": threshold_findings(proposed, baseline),
        "warnings": capacity_warnings(proposed),
    }

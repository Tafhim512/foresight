"""Builds the exact numeric fact set an explanation is allowed to use.

This is the contract that keeps the AI honest.  Every number an explanation
mentions must come from here, and here is built solely from stored simulation
results.  When an LLM is used, this is the only data it receives, and its
output is checked back against these numbers.
"""

from __future__ import annotations

from typing import Any

METRIC_LABELS: dict[str, str] = {
    "total_cost": "annual cost",
    "revenue": "annual revenue",
    "profit": "annual profit",
    "average_delivery_time": "average delivery time",
    "late_delivery_rate": "late delivery rate",
    "inventory_utilization": "inventory utilisation",
    "vehicle_utilization": "vehicle utilisation",
    "service_level": "service level",
    "stockout_rate": "stockout rate",
}

COST_LABELS: dict[str, str] = {
    "cost_transport": "transport",
    "cost_warehouse": "warehouse operating",
    "cost_vehicle_fixed": "fleet fixed",
    "cost_holding": "inventory holding",
    "cost_stockout_penalty": "stockout penalty",
    "cost_late_penalty": "late-delivery penalty",
}

RATE_METRICS = {
    "late_delivery_rate",
    "inventory_utilization",
    "vehicle_utilization",
    "service_level",
    "stockout_rate",
}


def build_fact_pack(result: Any, run: Any, scenario: Any, currency: str) -> dict[str, Any]:
    """Assemble every fact an explanation may cite."""
    comparison = result.comparison or {}
    risk = result.risk or {}
    percentiles = result.percentiles or {}

    facts: dict[str, Any] = {
        "currency": currency,
        "scenario_name": scenario.name if scenario else "",
        "scenario_changes": (result.network_summary or {}).get("changes", []),
        "runs": run.number_of_runs,
        "duration_days": run.duration_days,
        "has_baseline": bool(comparison),
        "outcome": {
            "total_cost": round(result.total_cost, 2),
            "revenue": round(result.revenue, 2),
            "profit": round(result.profit, 2),
            "average_delivery_time": round(result.average_delivery_time, 2),
            "late_delivery_rate": round(result.late_delivery_rate, 4),
            "service_level": round(result.service_level, 4),
            "vehicle_utilization": round(result.vehicle_utilization, 4),
            "inventory_utilization": round(result.inventory_utilization, 4),
            "stockout_rate": round(result.stockout_rate, 4),
        },
    }

    profit_stats = percentiles.get("profit", {})
    cost_stats = percentiles.get("total_cost", {})
    facts["spread"] = {
        "profit_p10": round(profit_stats.get("p10", 0.0), 2),
        "profit_p90": round(profit_stats.get("p90", 0.0), 2),
        "profit_median": round(profit_stats.get("median", 0.0), 2),
        "cost_p10": round(cost_stats.get("p10", 0.0), 2),
        "cost_p90": round(cost_stats.get("p90", 0.0), 2),
        "cost_uncertainty": round(cost_stats.get("uncertainty", 0.0), 2),
        "profit_uncertainty": round(profit_stats.get("uncertainty", 0.0), 2),
    }

    for w in risk.get("warnings", []):
        if w.get("kind") == "financial":
            facts["probability_of_loss"] = w.get("share_of_runs", 0.0)
    facts.setdefault("probability_of_loss", 0.0)

    if comparison:
        rows = {r["metric"]: r for r in comparison.get("rows", [])}
        facts["comparison"] = {
            "runs_compared": comparison.get("runs_compared"),
            "method": comparison.get("method"),
            "probability_profit_improves": comparison.get("probability_profit_improves"),
            "probability_cost_decreases": comparison.get("probability_cost_decreases"),
            "metrics": {
                k: {
                    "baseline": v["baseline"],
                    "proposed": v["proposed"],
                    "delta": v["delta"],
                    "delta_pct": v["delta_pct"],
                    "improved": v["improved"],
                    "probability_of_improvement": v["probability_of_improvement"],
                }
                for k, v in rows.items()
            },
        }
        components = comparison.get("cost_components", [])
        ranked = sorted(components, key=lambda c: -abs(c["delta"]))
        facts["cost_drivers"] = [
            {
                "component": c["component"],
                "label": COST_LABELS.get(c["component"], c["component"]),
                "baseline": c["baseline"],
                "proposed": c["proposed"],
                "delta": c["delta"],
            }
            for c in ranked
        ]

    facts["risk"] = {
        "top_drivers": [
            {
                "label": d["label"],
                "impact": d["impact"],
                "direction": d["direction"],
            }
            for d in risk.get("drivers", [])[:3]
        ],
        "warnings": [
            {"title": w["title"], "detail": w["detail"], "share_of_runs": w["share_of_runs"]}
            for w in risk.get("warnings", [])
        ],
        "thresholds": risk.get("thresholds", []),
        "disruption": risk.get("disruption"),
        "worst_decile": risk.get("worst_decile"),
    }

    facts["per_warehouse"] = result.per_warehouse or []
    return facts


def collect_allowed_numbers(facts: dict[str, Any]) -> set[float]:
    """Every numeric value present in the fact pack.

    Used to verify that LLM prose has not introduced a figure that the
    simulation never produced.
    """
    found: set[float] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)):
            found.add(float(node))

    walk(facts)
    return found

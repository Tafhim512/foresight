"""Assumption sensitivity: which of the unverified numbers actually move the answer?

This is measured, not asserted.  For every EDITABLE / ASSUMED assumption we
re-run the proposed network with that one value varied, keep everything else
fixed, and record what happens to the profit gap versus today.  The output is a
ranked list of "if this assumption were wrong, here is how the recommendation
would change" - exactly the audit a decision-maker needs.

Separate from `app.sim.risk.driver_sensitivity`, which sweeps the *stochastic*
drivers (demand level, fuel, traffic) across the simulated futures.  Here we
sweep the *modelled* assumptions (economics, the numbers typed into the change).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable, Protocol

from app.sim.scenario import apply_changes, parse_changes
from app.sim.types import NetworkSpec, SimParams

SimFunc = Callable[[NetworkSpec, SimParams, int, int], Any]


class _HasProfit(Protocol):
    metrics: dict[str, Any]


def _mean_profit(mc: _HasProfit) -> float:
    return float(mc.metrics["profit"].mean())


_SWEEP_FACTORS = (0.5, 1.25, 2.0)


@dataclass(slots=True)
class SweepPoint:
    factor: float
    value: float
    profit_delta_mean: float
    p_better_than_today: float


def run_sensitivity(
    *,
    proposed_spec: NetworkSpec,
    base_spec: NetworkSpec,
    params: SimParams,
    baseline_mean_profit: float,
    assumptions: list[dict[str, Any]],
    changes: list[dict[str, Any]],
    sim: SimFunc,
    n_runs: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Vary each sweepable assumption and return the measured impact on profit gap."""
    baseline = baseline_mean_profit

    groups: list[dict[str, Any]] = []

    for item in assumptions:
        if not item.get("sweepable"):
            continue
        target = item.get("target") or {}
        kind = target.get("kind")
        if kind not in ("economics", "change"):
            continue
        value = item.get("value")
        if not isinstance(value, (int, float)):
            continue
        value = float(value)

        points: list[SweepPoint] = []
        if kind == "economics":
            field = str(target.get("field"))
            for factor in _SWEEP_FACTORS:
                new_params = replace(params, **{field: value * factor})
                mc = sim(
                    proposed_spec,
                    new_params,
                    n_runs,
                    seed + (abs(hash(item["key"])) + int(factor * 1000)) % 100000,
                )
                delta = _mean_profit(mc) - baseline
                p_better = float((mc.metrics["profit"] > baseline).mean())
                points.append(SweepPoint(factor, value * factor, delta, p_better))
        else:
            points = _sweep_change(
                item, base_spec, params, value, changes, baseline_mean_profit, sim, n_runs, seed
            )

        if not points:
            continue

        groups.append(
            {
                "key": item.get("key"),
                "label": item.get("label"),
                "classification": item.get("classification"),
                "unit": item.get("unit", ""),
                "base_value": value,
                "base_delta": round(points[len(points) // 2].profit_delta_mean, 2),
                "points": [
                    {
                        "factor": round(p.factor, 3),
                        "value": round(p.value, 4),
                        "profit_delta_mean": round(p.profit_delta_mean, 2),
                        "p_better_than_today": round(p.p_better_than_today, 4),
                    }
                    for p in points
                ],
                "flips_sign": any(p.profit_delta_mean < 0 for p in points)
                and any(p.profit_delta_mean > 0 for p in points),
            }
        )

    groups.sort(
        key=lambda g: (
            not g["flips_sign"],
            -max(abs(p["profit_delta_mean"]) for p in g["points"]),
        )
    )
    return groups


def _sweep_change(
    item: dict[str, Any],
    base_spec: NetworkSpec,
    params: SimParams,
    current: float,
    changes: list[dict[str, Any]],
    baseline_mean_profit: float,
    sim: SimFunc,
    n_runs: int,
    seed: int,
) -> list[SweepPoint]:
    """Rebuild the proposed spec with one change field varied."""
    from copy import deepcopy

    target = item["target"]
    index = target["index"]
    field_name = target["field"]

    points: list[SweepPoint] = []
    for factor in _SWEEP_FACTORS:
        edited = deepcopy(changes)
        if index >= len(edited):
            continue
        new_val = current * factor
        ch = edited[index]
        if field_name == "count":
            ch[field_name] = int(round(new_val))
        else:
            ch[field_name] = new_val
        if ch.get("type") in (
            "set_warehouse_capacity",
            "set_warehouse_operating_cost",
            "set_vehicle_capacity",
        ):
            partner = "capacity" if field_name == "multiplier" else "multiplier"
            ch.pop(partner, None)
        try:
            spec = apply_changes(base_spec, parse_changes(edited))
        except ValueError:
            continue
        mc = sim(spec, params, n_runs, seed + (abs(hash(item["key"])) + int(factor * 1000)) % 100000)
        delta = _mean_profit(mc) - baseline_mean_profit
        p_better = float((mc.metrics["profit"] > baseline_mean_profit).mean())
        points.append(SweepPoint(factor, new_val, delta, p_better))
    return points

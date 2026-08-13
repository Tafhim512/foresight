"""Decision boundaries: at what scale does this decision stop paying off?

For the single knob that defines the decision (how big a warehouse, how many
vehicles, how steep the demand rise) we simulate the proposed network across a
range of that one value and find where the profit gap crosses zero.  The
result is a real break-even point - "opening a site smaller than X units is
pointless" - measured by re-running the engine, not read off a chart.

This is the one-dimensional cousin of `sensitivity.py`: sensitivity perturbs the
*assumed* numbers, boundaries sweep the *decided* number.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable

from app.sim.scenario import apply_changes, parse_changes
from app.sim.types import NetworkSpec, SimParams

SimFunc = Callable[[NetworkSpec, SimParams, int, int], Any]


@dataclass(slots=True)
class Knob:
    label: str
    unit: str
    values: list[float]
    make_spec: Callable[[float], NetworkSpec]


def _mean_profit(mc: Any) -> float:
    return float(mc.metrics["profit"].mean())


def _geom_range(lo: float, hi: float, n: int) -> list[float]:
    lo = max(lo, 1e-6)
    steps = [lo * (hi / lo) ** (i / (n - 1)) for i in range(n)]
    return [round(s, 3) for s in steps]


def _build_knob(
    primary: dict[str, Any],
    base_spec: NetworkSpec,
    changes: list[dict[str, Any]],
) -> Knob | None:
    kind = str(primary.get("type", ""))
    idx = changes.index(primary)
    edited_of = lambda **over: _apply_overrides(base_spec, changes, idx, over)

    if kind == "add_warehouse":
        cap = float(primary.get("capacity", 20000.0))
        return Knob(
            "New site capacity",
            "units",
            _geom_range(max(cap * 0.2, 500.0), cap * 3.0, 9),
            lambda v: edited_of(capacity=v),
        )
    if kind == "set_warehouse_capacity":
        return Knob(
            "Capacity change factor",
            "multiplier",
            [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5],
            lambda v: edited_of(multiplier=v, capacity=None),
        )
    if kind == "set_warehouse_operating_cost":
        return Knob(
            "Operating cost factor",
            "multiplier",
            [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5],
            lambda v: edited_of(multiplier=v, operating_cost=None),
        )
    if kind == "add_vehicles":
        cnt = max(int(primary.get("count", 1)), 1)
        return Knob(
            "Vehicles added",
            "count",
            [max(cnt - 1, 0), max(cnt // 2, 1), cnt, cnt * 2, cnt * 3],
            lambda v: edited_of(count=int(round(v))),
        )
    if kind == "set_vehicle_capacity":
        return Knob(
            "Vehicle capacity factor",
            "multiplier",
            [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5],
            lambda v: edited_of(multiplier=v, capacity=None),
        )
    if kind == "scale_demand":
        return Knob(
            "Demand factor",
            "multiplier",
            [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5],
            lambda v: edited_of(multiplier=v),
        )
    if kind == "set_fuel_price":
        return Knob(
            "Fuel price factor",
            "multiplier",
            [0.6, 0.8, 1.0, 1.25, 1.5, 1.75, 2.2],
            lambda v: edited_of(multiplier=v),
        )
    if kind == "set_delivery_cost":
        return Knob(
            "Delivery cost factor",
            "multiplier",
            [0.7, 0.85, 1.0, 1.15, 1.3, 1.5, 1.8],
            lambda v: edited_of(multiplier=v),
        )
    return None


def _apply_overrides(
    base_spec: NetworkSpec,
    changes: list[dict[str, Any]],
    idx: int,
    over: dict[str, Any],
) -> NetworkSpec:
    edited = deepcopy(changes)
    if idx < len(edited):
        edited[idx].update(over)
    return apply_changes(base_spec, parse_changes(edited))


def run_boundaries(
    *,
    base_spec: NetworkSpec,
    params: SimParams,
    baseline_mean_profit: float,
    changes: list[dict[str, Any]],
    sim: SimFunc,
    n_runs: int,
    seed: int,
) -> list[dict[str, Any]]:
    if not changes:
        return []
    primary = changes[0]
    knob = _build_knob(primary, base_spec, changes)
    if knob is None:
        return []

    series: list[dict[str, Any]] = []
    for i, value in enumerate(knob.values):
        spec = knob.make_spec(value)
        mc = sim(spec, params, n_runs, seed + i * 101)
        delta = _mean_profit(mc) - baseline_mean_profit
        series.append(
            {
                "value": value,
                "profit_delta_mean": round(delta, 2),
                "profit_mean": round(_mean_profit(mc), 2),
            }
        )

    # Break-even: first value where the sign of delta differs from the first.
    base_sign = 1 if series[0]["profit_delta_mean"] >= 0 else -1
    break_even: float | None = None
    crossing_direction: str | None = None
    for a, b in zip(series, series[1:], strict=False):
        if (1 if a["profit_delta_mean"] >= 0 else -1) != base_sign and base_sign != (
            1 if b["profit_delta_mean"] >= 0 else -1
        ):
            # interpolate zero crossing
            da, db = a["profit_delta_mean"], b["profit_delta_mean"]
            if db != da:
                frac = da / (da - db)
                break_even = a["value"] + frac * (b["value"] - a["value"])
                crossing_direction = "worse" if base_sign > 0 else "better"
            break

    first, last = series[0], series[-1]
    trend = "increases" if last["profit_delta_mean"] > first["profit_delta_mean"] else "decreases"

    return [
        {
            "knob_label": knob.label,
            "knob_unit": knob.unit,
            "baseline_value": knob.values[len(knob.values) // 2],
            "series": series,
            "break_even_value": round(break_even, 4) if break_even is not None else None,
            "crossing_direction": crossing_direction,
            "trend": trend,
            "at_max_value": {
                "value": last["value"],
                "profit_delta_mean": last["profit_delta_mean"],
            },
            "at_min_value": {
                "value": first["value"],
                "profit_delta_mean": first["profit_delta_mean"],
            },
        }
    ]

"""Executes one simulation run end to end and stores the result."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.config import settings
from app.db import session_scope
from app.logging_conf import get_logger
from app.models import Business, Customer, Scenario, SimulationResult, SimulationRun, Vehicle, Warehouse
from app.sim import risk as risk_mod
from app.sim.montecarlo import MonteCarloResult, run_monte_carlo
from app.sim.network import customer_flow_summary, resolve_network
from app.sim.scenario import apply_changes, base_spec, describe_changes, parse_changes
from app.sim.stats import (
    histogram,
    metric_stats,
    paired_probability_of_improvement,
    probability_of_loss,
)
from app.sim.types import DEFAULT_PARAMS, NetworkSpec

log = get_logger(__name__)

SUMMARY_FIELDS = (
    "total_cost",
    "revenue",
    "profit",
    "average_delivery_time",
    "late_delivery_rate",
    "inventory_utilization",
    "vehicle_utilization",
    "service_level",
    "stockout_rate",
)

# For these metrics a smaller number is a better outcome.
LOWER_IS_BETTER = {
    "total_cost",
    "average_delivery_time",
    "late_delivery_rate",
    "stockout_rate",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def build_spec_for_scenario(db, scenario: Scenario) -> NetworkSpec:
    """Resolve a scenario into a simulatable network."""
    business = db.get(Business, scenario.business_id)
    if business is None:
        raise ValueError("Business not found for scenario.")
    warehouses = db.query(Warehouse).filter(Warehouse.business_id == business.id).all()
    customers = db.query(Customer).filter(Customer.business_id == business.id).all()
    vehicles = db.query(Vehicle).filter(Vehicle.business_id == business.id).all()

    spec = base_spec(business, warehouses, customers, vehicles)
    changes = parse_changes(scenario.changes or [])
    if changes:
        spec = apply_changes(spec, changes)
    return spec


def summarise(mc: MonteCarloResult) -> dict[str, float]:
    out = {f: float(mc.metrics[f].mean()) for f in SUMMARY_FIELDS}
    out["probability_of_loss"] = probability_of_loss(mc.metrics["profit"])
    for f in (
        "cost_transport",
        "cost_vehicle_fixed",
        "cost_warehouse",
        "cost_holding",
        "cost_stockout_penalty",
        "cost_late_penalty",
        "delivered_units",
        "lost_units",
        "demand_units",
    ):
        out[f] = float(mc.metrics[f].mean())
    return out


def build_comparison(
    proposed: MonteCarloResult, baseline: MonteCarloResult
) -> dict[str, Any]:
    """Paired baseline-vs-proposal comparison under common random numbers."""
    rows: list[dict[str, Any]] = []
    n = min(proposed.n_runs, baseline.n_runs)

    for field in SUMMARY_FIELDS:
        p = proposed.metrics[field][:n]
        b = baseline.metrics[field][:n]
        lower_better = field in LOWER_IS_BETTER
        base_mean = float(b.mean())
        prop_mean = float(p.mean())
        delta = prop_mean - base_mean
        pct = (delta / abs(base_mean) * 100.0) if abs(base_mean) > 1e-9 else 0.0
        improved = (delta < 0) if lower_better else (delta > 0)
        rows.append(
            {
                "metric": field,
                "baseline": round(base_mean, 4),
                "proposed": round(prop_mean, 4),
                "delta": round(delta, 4),
                "delta_pct": round(pct, 2),
                "lower_is_better": lower_better,
                "improved": bool(improved),
                "probability_of_improvement": round(
                    paired_probability_of_improvement(p, b, lower_better), 4
                ),
                "paired_mean_delta": round(float((p - b).mean()), 4),
            }
        )

    cost_rows = []
    for field in (
        "cost_transport",
        "cost_warehouse",
        "cost_vehicle_fixed",
        "cost_holding",
        "cost_stockout_penalty",
        "cost_late_penalty",
    ):
        b = float(baseline.metrics[field][:n].mean())
        p = float(proposed.metrics[field][:n].mean())
        cost_rows.append(
            {
                "component": field,
                "baseline": round(b, 2),
                "proposed": round(p, 2),
                "delta": round(p - b, 2),
            }
        )

    profit_delta = proposed.metrics["profit"][:n] - baseline.metrics["profit"][:n]
    return {
        "runs_compared": int(n),
        "method": "common random numbers (paired runs)",
        "rows": rows,
        "cost_components": cost_rows,
        "profit_delta": metric_stats(profit_delta),
        "probability_profit_improves": round(float((profit_delta > 0).mean()), 4),
        "probability_cost_decreases": round(
            float(
                (
                    proposed.metrics["total_cost"][:n] < baseline.metrics["total_cost"][:n]
                ).mean()
            ),
            4,
        ),
    }


def per_warehouse_summary(mc: MonteCarloResult, spec: NetworkSpec) -> list[dict[str, Any]]:
    names = mc.warehouse_names
    flows = {f["warehouse"]: f for f in customer_flow_summary(spec, resolve_network(spec))}
    rows: list[dict[str, Any]] = []
    for i, name in enumerate(names):
        info = flows.get(name, {})
        rows.append(
            {
                "warehouse": name,
                "delivered_units": round(
                    float(mc.per_warehouse["per_warehouse_delivered"][:, i].mean()), 1
                ),
                "lost_units": round(
                    float(mc.per_warehouse["per_warehouse_lost"][:, i].mean()), 1
                ),
                "transport_cost": round(
                    float(mc.per_warehouse["per_warehouse_cost"][:, i].mean()), 1
                ),
                "avg_inventory": round(
                    float(mc.per_warehouse["per_warehouse_inventory"][:, i].mean()), 1
                ),
                "vehicle_days": round(
                    float(mc.per_warehouse["per_warehouse_trips"][:, i].mean()), 1
                ),
                "customer_count": info.get("customer_count", 0),
                "assigned_demand": info.get("assigned_demand", 0.0),
                "mean_distance_km": info.get("mean_distance_km", 0.0),
                "vehicles": info.get("vehicles", 0),
                "capacity": info.get("capacity", 0.0),
                "latitude": info.get("latitude"),
                "longitude": info.get("longitude"),
            }
        )
    return rows


def network_summary(spec: NetworkSpec) -> dict[str, Any]:
    resolved = resolve_network(spec)
    return {
        "warehouses": customer_flow_summary(spec, resolved),
        "customer_count": len(spec.customers),
        "vehicle_count": len(spec.vehicles),
        "total_daily_demand": round(
            sum(c.daily_demand for c in spec.customers) * spec.demand_multiplier, 1
        ),
        "total_capacity": round(sum(w.capacity for w in spec.warehouses), 1),
        "customers": [
            {
                "name": c.name,
                "latitude": c.latitude,
                "longitude": c.longitude,
                "daily_demand": round(c.daily_demand * spec.demand_multiplier, 2),
                "warehouse": (
                    resolved.warehouse_names[resolved.assignment[i]]
                    if resolved.assignment[i] >= 0
                    else None
                ),
            }
            for i, c in enumerate(spec.customers)
        ],
    }


def execute_run(run_id: str) -> None:
    """Run the Monte Carlo job for `run_id` and persist the result."""
    from app.jobs.runner import get_executor, is_cancelled, set_progress

    with session_scope() as db:
        run = db.get(SimulationRun, run_id)
        if run is None:
            raise ValueError(f"Run {run_id} not found")
        scenario = db.get(Scenario, run.scenario_id)
        if scenario is None:
            raise ValueError("Scenario not found")
        baseline_scenario = (
            db.get(Scenario, run.baseline_scenario_id) if run.baseline_scenario_id else None
        )

        proposed_spec = build_spec_for_scenario(db, scenario)
        baseline_spec = (
            build_spec_for_scenario(db, baseline_scenario) if baseline_scenario else None
        )
        change_text = describe_changes(parse_changes(scenario.changes or []))

        run.status = "running"
        run.started_at = _utcnow()
        run.completed_runs = 0
        n_runs = run.number_of_runs
        days = run.duration_days
        seed = run.seed

    executor = get_executor()
    total_units = n_runs * (2 if baseline_spec is not None else 1)
    completed_offset = 0

    def _progress(done: int) -> None:
        # Progress is reported across both legs of a comparison so the bar
        # advances smoothly rather than jumping back to zero.
        scaled = int((completed_offset + done) / total_units * n_runs)
        set_progress(run_id, min(scaled, n_runs))

    def _cancelled() -> bool:
        return is_cancelled(run_id)

    log.info("Run %s: simulating %d futures over %d days", run_id[:8], n_runs, days)

    proposed_mc = run_monte_carlo(
        proposed_spec,
        n_runs=n_runs,
        duration_days=days,
        seed=seed,
        params=DEFAULT_PARAMS,
        workers=settings.sim_workers,
        chunk_size=settings.sim_chunk_size,
        executor=executor,
        progress=_progress,
        should_cancel=_cancelled,
    )
    completed_offset = n_runs

    baseline_mc: MonteCarloResult | None = None
    if baseline_spec is not None and not _cancelled():
        # Same master seed => common random numbers => paired comparison.
        baseline_mc = run_monte_carlo(
            baseline_spec,
            n_runs=n_runs,
            duration_days=days,
            seed=seed,
            params=DEFAULT_PARAMS,
            workers=settings.sim_workers,
            chunk_size=settings.sim_chunk_size,
            executor=executor,
            progress=_progress,
            should_cancel=_cancelled,
        )

    if _cancelled():
        with session_scope() as db:
            run = db.get(SimulationRun, run_id)
            if run is not None:
                run.status = "cancelled"
                run.completed_at = _utcnow()
        log.info("Run %s cancelled", run_id[:8])
        return

    summary = summarise(proposed_mc)
    percentiles = {f: metric_stats(proposed_mc.metrics[f]) for f in SUMMARY_FIELDS}
    hists = {
        f: histogram(proposed_mc.metrics[f])
        for f in ("total_cost", "profit", "average_delivery_time", "late_delivery_rate")
    }
    comparison = build_comparison(proposed_mc, baseline_mc) if baseline_mc else None
    risk = risk_mod.build_risk_report(proposed_mc, baseline_mc)
    drivers = {
        "demand_level": metric_stats(proposed_mc.metrics["driver_demand_level"]),
        "fuel_index": metric_stats(proposed_mc.metrics["driver_fuel_index"]),
        "traffic_index": metric_stats(proposed_mc.metrics["driver_traffic_index"]),
        "lead_time": metric_stats(proposed_mc.metrics["driver_lead_time"]),
        "disruption_share": round(float(proposed_mc.metrics["driver_disruption"].mean()), 4),
    }

    net = network_summary(proposed_spec)
    net["changes"] = change_text
    if baseline_mc is not None:
        net["baseline_summary"] = summarise(baseline_mc)

    with session_scope() as db:
        run = db.get(SimulationRun, run_id)
        if run is None:
            return
        existing = db.query(SimulationResult).filter(SimulationResult.run_id == run_id).first()
        if existing is not None:
            db.delete(existing)
            db.flush()

        db.add(
            SimulationResult(
                run_id=run_id,
                total_cost=summary["total_cost"],
                revenue=summary["revenue"],
                profit=summary["profit"],
                average_delivery_time=summary["average_delivery_time"],
                late_delivery_rate=summary["late_delivery_rate"],
                inventory_utilization=summary["inventory_utilization"],
                vehicle_utilization=summary["vehicle_utilization"],
                service_level=summary["service_level"],
                stockout_rate=summary["stockout_rate"],
                percentiles=percentiles,
                distributions=hists,
                per_warehouse=per_warehouse_summary(proposed_mc, proposed_spec),
                drivers=drivers,
                risk=risk,
                comparison=comparison,
                network_summary=net,
            )
        )
        run.status = "completed"
        run.completed_runs = proposed_mc.n_runs
        run.completed_at = _utcnow()

    log.info("Run %s completed (%d futures)", run_id[:8], proposed_mc.n_runs)

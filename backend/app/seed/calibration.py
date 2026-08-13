"""Demo-network calibration.

The demo business must behave like a plausible mid-size distributor: a fleet
that is busy but not drowning, a small but real late-delivery rate, and a
positive margin.  These targets are asserted by the test suite.

Critically, when calibration fails the fix is to adjust the DEMO DATA or the
documented model assumptions -- never the simulation results.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.seed.demo import build_demo_payload
from app.sim.engine import simulate_chunk
from app.sim.network import resolve_network
from app.sim.types import (
    DEFAULT_PARAMS,
    CustomerSpec,
    NetworkSpec,
    SimParams,
    VehicleSpec,
    WarehouseSpec,
)


@dataclass(frozen=True)
class Band:
    low: float
    high: float

    def contains(self, v: float) -> bool:
        return self.low <= v <= self.high


# Acceptance bands for the demo baseline.
#
# Nova Distribution is deliberately modelled as a business with a real,
# simulatable problem: its primary Dhaka DC is space-constrained and runs at
# 100% of sustainable throughput while serving a northern corridor that is ~34%
# of demand.  That is why the baseline late-delivery rate sits above what a
# comfortable operator would accept -- it is the weakness the product exists to
# find.  These bands assert "plausible business", not "comfortable business".
TARGETS: dict[str, Band] = {
    "vehicle_utilization": Band(0.60, 0.85),
    "late_delivery_rate": Band(0.05, 0.15),
    "average_delivery_time": Band(12.0, 24.0),
    "service_level": Band(0.95, 1.0),
    "inventory_utilization": Band(0.25, 0.80),
    "profit_margin": Band(0.03, 0.25),
}

# The flagship demo question must genuinely pay off, and it must do so because
# the engine says so.  If these ever fail, fix the demo data or the documented
# model assumptions -- never the results.
GAZIPUR_MUST_IMPROVE: dict[str, str] = {
    "total_cost": "lower",
    "profit": "higher",
    "average_delivery_time": "lower",
    "late_delivery_rate": "lower",
    "service_level": "higher",
}


def demo_spec() -> NetworkSpec:
    """Build the demo NetworkSpec straight from the generator (no DB)."""
    p = build_demo_payload()
    return NetworkSpec(
        warehouses=tuple(
            WarehouseSpec(
                name=w["name"],
                latitude=w["latitude"],
                longitude=w["longitude"],
                capacity=w["capacity"],
                operating_cost=w["operating_cost"],
                initial_inventory=w["current_inventory"],
            )
            for w in p["warehouses"]
        ),
        customers=tuple(
            CustomerSpec(
                name=c["name"],
                latitude=c["latitude"],
                longitude=c["longitude"],
                daily_demand=c["daily_demand"],
                priority=c["priority"],
            )
            for c in p["customers"]
        ),
        vehicles=tuple(
            VehicleSpec(
                name=v["name"],
                capacity=v["capacity"],
                operating_cost=v["operating_cost"],
                speed=v["speed"],
                fixed_daily_cost=v["fixed_daily_cost"],
            )
            for v in p["vehicles"]
        ),
    )


def gazipur_spec(base: NetworkSpec | None = None) -> NetworkSpec:
    """The flagship what-if: add a Gazipur DC to the demo network."""
    from app.sim.scenario import apply_changes
    from app.schemas.changes import AddWarehouse

    spec = base or demo_spec()
    return apply_changes(
        spec,
        [
            AddWarehouse(
                name="Gazipur DC",
                latitude=23.9999,
                longitude=90.4203,
                capacity=25_000.0,
                operating_cost=375_000.0,
            )
        ],
    )


def measure(
    spec: NetworkSpec,
    runs: int = 400,
    days: int = 365,
    seed: int = 7,
    params: SimParams = DEFAULT_PARAMS,
) -> dict[str, float]:
    resolved = resolve_network(spec, params)
    out = simulate_chunk(
        resolved,
        n_runs=runs,
        duration_days=days,
        seed_seq=np.random.SeedSequence(seed),
        spec_fuel_multiplier=spec.fuel_multiplier,
        params=params,
    )
    revenue = float(out.revenue.mean())
    profit = float(out.profit.mean())
    return {
        "total_cost": float(out.total_cost.mean()),
        "revenue": revenue,
        "profit": profit,
        "profit_margin": profit / revenue if revenue > 0 else 0.0,
        "average_delivery_time": float(out.average_delivery_time.mean()),
        "late_delivery_rate": float(out.late_delivery_rate.mean()),
        "service_level": float(out.service_level.mean()),
        "vehicle_utilization": float(out.vehicle_utilization.mean()),
        "inventory_utilization": float(out.inventory_utilization.mean()),
        "stockout_rate": float(out.stockout_rate.mean()),
        "delivered_units": float(out.delivered_units.mean()),
        "cost_transport": float(out.cost_transport.mean()),
        "cost_warehouse": float(out.cost_warehouse.mean()),
        "cost_vehicle_fixed": float(out.cost_vehicle_fixed.mean()),
        "cost_holding": float(out.cost_holding.mean()),
        "cost_stockout_penalty": float(out.cost_stockout_penalty.mean()),
        "cost_late_penalty": float(out.cost_late_penalty.mean()),
    }


def check(metrics: dict[str, float]) -> list[str]:
    """Return a list of human-readable calibration failures (empty == pass)."""
    problems: list[str] = []
    for key, band in TARGETS.items():
        v = metrics.get(key)
        if v is None:
            problems.append(f"{key}: missing")
        elif not band.contains(v):
            problems.append(f"{key} = {v:.4f} outside [{band.low}, {band.high}]")
    return problems


def report() -> None:  # pragma: no cover - developer utility
    base = demo_spec()
    m = measure(base)
    print("--- DEMO BASELINE ---")
    for k, v in m.items():
        print(f"  {k:26s} {v:>16,.4f}")
    problems = check(m)
    print("  calibration:", "PASS" if not problems else "FAIL")
    for p in problems:
        print("    !", p)

    g = measure(gazipur_spec(base))
    print("--- + GAZIPUR DC ---")
    for k, v in g.items():
        print(f"  {k:26s} {v:>16,.4f}")
    print("--- DELTA ---")
    for k in ("total_cost", "profit", "average_delivery_time", "late_delivery_rate"):
        d = (g[k] - m[k]) / abs(m[k]) * 100 if m[k] else 0.0
        print(f"  {k:26s} {d:>+10.2f}%")


if __name__ == "__main__":  # pragma: no cover
    report()

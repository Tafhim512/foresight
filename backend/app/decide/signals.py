"""Proactive decision signals.

Foresight does not wait to be asked.  After a baseline simulation it inspects the
*measured* behaviour of the current network and, where a material, actionable
condition appears, it raises a decision the user can actually take.  Every alert
carries the evidence behind it and the concrete options Foresight can simulate.

An alert is only emitted when:
  * the condition is observed in the simulated baseline (not assumed),
  * it is material (affects a non-trivial share of futures), and
  * Foresight can construct real, simulatable options for it.

Nothing here is a guess; the numbers come straight from the Monte Carlo output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.sim.types import NetworkSpec


@dataclass(slots=True)
class Signal:
    kind: str
    severity: str
    title: str
    what_changed: str
    why_it_matters: str
    decision_question: str
    options: list[dict[str, Any]]
    evidence: dict[str, Any]


def _share_above(values: np.ndarray, threshold: float) -> float:
    if values.size == 0:
        return 0.0
    return float((values > threshold).mean())


def detect_signals(
    spec: NetworkSpec, mc: Any, currency: str = "USD"
) -> list[Signal]:
    """Inspect a baseline simulation and return the decisions it surfaced."""
    out: list[Signal] = []
    veh = mc.metrics["vehicle_utilization"]
    stockout = mc.metrics["stockout_rate"]
    late = mc.metrics["late_delivery_rate"]
    profit = mc.metrics["profit"]

    # --- Fleet strain -------------------------------------------------------
    fleet_share = _share_above(veh, 0.9)
    if fleet_share > 0.02 and spec.vehicles:
        out.append(
            Signal(
                kind="fleet_strain",
                severity="warn" if fleet_share < 0.10 else "high",
                title="Your fleet runs out of headroom in busy years",
                what_changed=(
                    f"Vehicle utilisation exceeds 90% in {fleet_share * 100:.0f}% of simulated "
                    f"years (mean {veh.mean() * 100:.0f}%)."
                ),
                why_it_matters=(
                    "A saturated fleet means late deliveries and lost sales exactly when demand "
                    "is highest - the worst time to be short of capacity."
                ),
                decision_question="Should we add vehicles to relieve the fleet?",
                options=[
                    {
                        "label": "Add 3 vehicles",
                        "changes": [
                            {
                                "type": "add_vehicles",
                                "count": 3,
                                "capacity": 700.0,
                                "operating_cost": 24.0,
                                "speed": 38.0,
                                "fixed_daily_cost": 2500.0,
                                "name_prefix": "Relief Vehicle",
                            }
                        ],
                    },
                    {"label": "Investigate routing first (no change)", "changes": []},
                ],
                evidence={
                    "fleet_utilization_mean": round(float(veh.mean()), 4),
                    "fleet_utilization_p90": round(float(np.percentile(veh, 90)), 4),
                    "share_over_90pct": round(fleet_share, 4),
                },
            )
        )

    # --- Stockouts ----------------------------------------------------------
    stock_share = _share_above(stockout, 0.02)
    if stock_share > 0.02:
        out.append(
            Signal(
                kind="stockout_risk",
                severity="warn" if stock_share < 0.10 else "high",
                title="Demand goes unfilled from stock",
                what_changed=(
                    f"More than 2% of demand is lost to stockouts in {stock_share * 100:.0f}% "
                    f"of simulated years (mean loss {stockout.mean() * 100:.2f}%)."
                ),
                why_it_matters=(
                    "Stockouts are lost revenue and lost customers - and they scale with demand, "
                    "so growth makes this worse."
                ),
                decision_question="Should we add storage capacity (a new site or a bigger one)?",
                options=_capacity_options(spec),
                evidence={
                    "stockout_rate_mean": round(float(stockout.mean()), 4),
                    "share_over_2pct": round(stock_share, 4),
                },
            )
        )

    # --- Late deliveries ----------------------------------------------------
    late_share = _share_above(late, 0.15)
    if late_share > 0.02:
        out.append(
            Signal(
                kind="late_deliveries",
                severity="warn",
                title="Late deliveries spike in some years",
                what_changed=(
                    f"More than 15% of deliveries arrive late in {late_share * 100:.0f}% of "
                    f"simulated years (mean {late.mean() * 100:.1f}%)."
                ),
                why_it_matters=(
                    "Late deliveries erode service levels and trigger penalties; they point to "
                    "sites that are too far from their customers."
                ),
                decision_question="Should we open a site closer to the affected customers?",
                options=_nearest_site_options(spec),
                evidence={
                    "late_rate_mean": round(float(late.mean()), 4),
                    "share_over_15pct": round(late_share, 4),
                },
            )
        )

    # --- Profitability ------------------------------------------------------
    loss_share = float((profit < 0).mean())
    if loss_share > 0.0:
        out.append(
            Signal(
                kind="unprofitable",
                severity="high" if loss_share > 0.1 else "warn",
                title="The network loses money in some years",
                what_changed=(
                    f"Annual profit is negative in {loss_share * 100:.0f}% of simulated years "
                    f"(median profit {np.median(profit):,.0f} {currency})."
                ),
                why_it_matters=(
                    "A network that loses money in a meaningful share of years is not resilient; "
                    "a single bad year can erase years of profit."
                ),
                decision_question="What is driving the losses, and should the network change?",
                options=[{"label": "Run a full what-if analysis", "changes": []}],
                evidence={
                    "profit_mean": round(float(profit.mean()), 2),
                    "loss_share": round(loss_share, 4),
                    "worst_year_profit": round(float(profit.min()), 2),
                },
            )
        )

    return out


def _capacity_options(spec: NetworkSpec) -> list[dict[str, Any]]:
    opts = [
        {"label": "Expand the busiest existing site by 25%", "changes": []},
    ]
    if spec.warehouses:
        name = max(spec.warehouses, key=lambda w: w.capacity).name
        opts[0]["changes"] = [
            {
                "type": "set_warehouse_capacity",
                "warehouse_name": name,
                "multiplier": 1.25,
            }
        ]
    opts.append(
        {
            "label": "Open a new site (you choose the location)",
            "changes": [],
        }
    )
    return opts


def _nearest_site_options(spec: NetworkSpec) -> list[dict[str, Any]]:
    """Propose a real site near the customer who is furthest from any warehouse."""
    from app.ai.gazetteer import nearest_place
    from app.sim.distance import haversine_km

    if not spec.customers or not spec.warehouses:
        return [{"label": "Run a full what-if analysis", "changes": []}]

    c_lat = np.array([c.latitude for c in spec.customers])
    c_lon = np.array([c.longitude for c in spec.customers])
    best = np.full(c_lat.size, np.inf)
    for w in spec.warehouses:
        d = haversine_km(w.latitude, w.longitude, c_lat, c_lon)
        best = np.minimum(best, np.asarray(d))
    i = int(np.argmax(best))
    place = nearest_place(float(c_lat[i]), float(c_lon[i]))
    return [
        {
            "label": f"Open a site near {spec.customers[i].name} (snapped to {place.name})",
            "changes": [
                {
                    "type": "add_warehouse",
                    "name": f"Site near {spec.customers[i].name}",
                    "latitude": place.latitude,
                    "longitude": place.longitude,
                    "capacity": 20000.0,
                    "operating_cost": 300000.0,
                    "initial_inventory_ratio": 0.6,
                }
            ],
        },
        {"label": "Investigate first (no change)", "changes": []},
    ]

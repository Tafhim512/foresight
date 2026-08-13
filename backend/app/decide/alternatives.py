"""Alternative decisions, generated honestly.

Each alternative is a *real* decision the business could take, expressed as the
same change DSL the engine understands.  Every one is later simulated by the
analysis engine and ranked on measured results - none of the "alternatives"
here are asserted to be good.  Three sources feed the list:

  1. Do nothing (the current network) - always offered.
  2. Rule-based variations derived from the proposed change (a smaller version,
     expanding an existing site instead of opening a new one, ...).
  3. Agent proposals from the existing agent framework, re-simulated here.

The generator returns lightweight candidate records; the heavy simulation
happens in `analysis.py`.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from app.sim.types import NetworkSpec


@dataclass(slots=True)
class Candidate:
    key: str
    label: str
    kind: str  # baseline | derived | agent
    changes: list[dict[str, Any]]
    rationale: str
    involves_capex: bool = False


def _nearest_warehouse(base_spec: NetworkSpec, lat: float, lon: float) -> str | None:
    from app.sim.distance import haversine_km

    best, best_d = None, float("inf")
    for w in base_spec.warehouses:
        d = haversine_km(lat, lon, w.latitude, w.longitude)
        if d < best_d:
            best, best_d = w.name, d
    return best


def generate_candidates(
    *,
    base_spec: NetworkSpec,
    changes: list[dict[str, Any]],
    primary_kind: str,
    business_currency: str = "USD",
) -> list[Candidate]:
    candidates: list[Candidate] = []

    candidates.append(
        Candidate(
            key="do_nothing",
            label="Keep the current network (do nothing)",
            kind="baseline",
            changes=[],
            rationale=(
                "The decision is measured against today's network. Doing nothing is "
                "always an option and is the reference point for every comparison."
            ),
        )
    )

    if not changes:
        return candidates

    primary = changes[0]
    kind = str(primary.get("type", ""))

    if kind == "add_warehouse":
        cap = float(primary.get("capacity", 20000.0))
        name = primary.get("name", "new site")
        lat, lon = primary.get("latitude"), primary.get("longitude")
        nearest = _nearest_warehouse(base_spec, lat, lon) if lat is not None else None

        candidates.append(
            Candidate(
                key="smaller_site",
                label=f"Open '{name}' at half the capacity",
                kind="derived",
                changes=[
                    {**dict(primary), "capacity": max(cap * 0.5, 500.0)}
                ],
                rationale=(
                    f"The proposal adds {cap:,.0f} units of capacity. A smaller site "
                    f"({cap * 0.5:,.0f} units) costs less to run and may already capture "
                    "most of the benefit if demand is not uniformly high."
                ),
                involves_capex=True,
            )
        )
        if nearest is not None:
            new_cap = max(cap + 1.0, 1.0)
            candidates.append(
                Candidate(
                    key="expand_existing",
                    label=f"Expand '{nearest}' instead of opening a new site",
                    kind="derived",
                    changes=[
                        {
                            "type": "set_warehouse_capacity",
                            "warehouse_name": nearest,
                            "capacity": new_cap,
                        }
                    ],
                    rationale=(
                        f"Rather than a new site, adding {cap:,.0f} units to the existing "
                        f"site '{nearest}' (closest to the proposed location) avoids a "
                        "second fixed cost and may serve the same demand if it is nearby."
                    ),
                    involves_capex=True,
                )
            )

    elif kind == "add_vehicles":
        cnt = max(int(primary.get("count", 1)), 1)
        half = max(cnt // 2, 1)
        candidates.append(
            Candidate(
                key="fewer_vehicles",
                label=f"Add {half} vehicle(s) instead of {cnt}",
                kind="derived",
                changes=[{**dict(primary), "count": half}],
                rationale=(
                    f"The proposal adds {cnt} vehicles. Adding {half} tests whether the "
                    "service improvement is worth the full fleet, since each vehicle is a "
                    "fixed daily cost."
                ),
                involves_capex=True,
            )
        )

    elif kind == "set_warehouse_capacity":
        candidates.append(
            Candidate(
                key="no_capacity_change",
                label="Do not change capacity",
                kind="derived",
                changes=[],
                rationale=(
                    "The proposal resizes a site. Reverting to today's capacity isolates "
                    "how much of the gain comes from the resize alone."
                ),
                involves_capex=False,
            )
        )

    elif kind == "scale_demand":
        # An exposure, not a choice: the only real alternative is how to respond.
        mult = float(primary.get("multiplier", 1.0))
        extra_demand = max(0.0, (mult - 1.0)) * float(
            sum(c.daily_demand for c in base_spec.customers) * base_spec.demand_multiplier
        )
        if extra_demand > 0:
            vehicles_needed = max(1, int(round(extra_demand / 700.0)))
            candidates.append(
                Candidate(
                    key="add_fleet_to_absorb",
                    label=f"Add {vehicles_needed} vehicles to absorb the demand rise",
                    kind="derived",
                    changes=[
                        {
                            "type": "add_vehicles",
                            "count": vehicles_needed,
                            "capacity": 700.0,
                            "operating_cost": 24.0,
                            "speed": 38.0,
                            "fixed_daily_cost": 2500.0,
                            "name_prefix": "Surge Vehicle",
                        }
                    ],
                    rationale=(
                        f"Demand rising to x{mult:.2f} adds ~{extra_demand:,.0f} units/day. "
                        f"Roughly {vehicles_needed} extra vehicles could carry it without "
                        "lengthening delivery times, at a known daily cost."
                    ),
                    involves_capex=True,
                )
            )

    # Always try the agent proposals as additional candidates.
    candidates.extend(_agent_candidates(base_spec, business_currency))

    return candidates


def _agent_candidates(base_spec: NetworkSpec, currency: str) -> list[Candidate]:
    """Reuse the existing agent framework for genuine extra options."""
    try:
        from app.agents.orchestrator import run_agent_cycle

        cycle = run_agent_cycle(
            base_spec, currency, n_runs=350, duration_days=365, seed=909, workers=1
        )
    except Exception:
        return []

    out: list[Candidate] = []
    for rank, proposal in enumerate(cycle.get("proposals", []), start=1):
        if proposal.get("finance_verdict") != "approved":
            continue
        ch = proposal.get("changes") or []
        if not ch:
            continue
        out.append(
            Candidate(
                key=f"agent.{proposal.get('agent')}.{rank}",
                label=f"{proposal.get('agent', 'Agent')}: {proposal.get('title', 'proposal')}",
                kind="agent",
                changes=[dict(c) for c in ch],
                rationale=proposal.get("rationale", "")
                + (
                    f" (Finance note: {proposal.get('finance_reason', '')}"
                    if proposal.get("finance_reason")
                    else ""
                ),
                involves_capex=True,
            )
        )
    return out

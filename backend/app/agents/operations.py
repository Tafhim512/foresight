"""Operations agent: improve operational efficiency."""

from __future__ import annotations

from app.agents.base import Agent, Observation, ProposedAction
from app.schemas.changes import AddVehicles, SetWarehouseCapacity

MAX_VEHICLES_TO_ADD = 6


class OperationsAgent:
    name = "Operations Agent"
    goal = "Improve service: cut late deliveries and lift fill rate."
    constraints = (
        "May not propose more than 6 new vehicles at once.",
        "May not shrink an existing warehouse below its current utilisation.",
    )
    available_actions = ("add_vehicles", "set_warehouse_capacity")

    def observe(self, observation: Observation) -> Observation:
        return observation

    def propose(self, observation: Observation) -> list[ProposedAction]:
        m = observation.metrics
        out: list[ProposedAction] = []

        late = m.get("late_delivery_rate", 0.0)
        veh_util = m.get("vehicle_utilization", 0.0)
        service = m.get("service_level", 1.0)

        # Fleet is the binding constraint on lateness.
        if late > 0.05 or veh_util > 0.7:
            fleet = max(len(observation.spec.vehicles), 1)
            add = max(2, min(MAX_VEHICLES_TO_ADD, round(fleet * 0.15)))
            mean_cap = (
                sum(v.capacity for v in observation.spec.vehicles) / fleet
                if observation.spec.vehicles
                else 260.0
            )
            out.append(
                ProposedAction(
                    agent=self.name,
                    title=f"Add {add} delivery vehicles",
                    rationale=(
                        f"Late deliveries are running at {late * 100:.1f}% with the fleet at "
                        f"{veh_util * 100:.0f}% utilisation, so dispatch capacity is the "
                        f"binding constraint on service."
                    ),
                    changes=[
                        AddVehicles(
                            count=add,
                            capacity=round(mean_cap, 0),
                            operating_cost=22.0,
                            speed=38.0,
                            fixed_daily_cost=1600.0,
                        )
                    ],
                    expected_direction="lower late deliveries",
                    estimated_annual_opex_delta=add * 1600.0 * 365.0,
                )
            )

        # Storage is the binding constraint on fill rate.
        if service < 0.99 and observation.per_warehouse:
            worst = max(
                observation.per_warehouse,
                key=lambda w: w.get("lost_units", 0.0),
            )
            if worst.get("lost_units", 0.0) > 0 and worst.get("capacity", 0) > 0:
                out.append(
                    ProposedAction(
                        agent=self.name,
                        title=f"Expand {worst['warehouse']} capacity by 20%",
                        rationale=(
                            f"{worst['warehouse']} loses the most demand to stockouts "
                            f"({worst.get('lost_units', 0):,.0f} units a year), so it is the "
                            f"site where extra storage buys the most service."
                        ),
                        changes=[
                            SetWarehouseCapacity(
                                warehouse_name=worst["warehouse"], multiplier=1.2
                            )
                        ],
                        expected_direction="higher service level",
                        estimated_annual_opex_delta=worst.get("capacity", 0) * 0.2 * 15.0 * 12,
                    )
                )

        return out


_: type[Agent] = OperationsAgent  # structural conformance check

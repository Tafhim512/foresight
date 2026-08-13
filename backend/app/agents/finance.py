"""Finance agent: guard the financial outcome.

It both proposes cost-side changes and reviews other agents' proposals. Its
veto is advisory only -- the simulation engine still decides what actually
happens, and a vetoed idea is reported with the reason so the user can judge.
"""

from __future__ import annotations

from app.agents.base import Agent, Observation, ProposedAction, Verdict
from app.schemas.changes import RemoveVehicles

# A proposal is challenged when its added opex exceeds this share of profit.
OPEX_PROFIT_SHARE_LIMIT = 0.60


class FinanceAgent:
    name = "Finance Agent"
    goal = "Protect margin: avoid spending that does not pay for itself."
    constraints = (
        "Rejects proposals whose added operating cost exceeds 60% of current annual profit.",
        "Will not propose cuts that would leave fewer than 5 vehicles.",
    )
    available_actions = ("remove_vehicles", "review")

    def observe(self, observation: Observation) -> Observation:
        return observation

    def propose(self, observation: Observation) -> list[ProposedAction]:
        m = observation.metrics
        out: list[ProposedAction] = []

        veh_util = m.get("vehicle_utilization", 1.0)
        fleet = len(observation.spec.vehicles)

        # An idle fleet is pure cost.
        if veh_util < 0.55 and fleet > 6:
            cut = max(1, min(4, round(fleet * 0.12)))
            out.append(
                ProposedAction(
                    agent=self.name,
                    title=f"Retire {cut} underused vehicles",
                    rationale=(
                        f"The fleet is only {veh_util * 100:.0f}% utilised, so {cut} vehicles "
                        f"are carrying fixed cost without earning it back."
                    ),
                    changes=[RemoveVehicles(count=cut)],
                    expected_direction="lower fixed cost",
                    estimated_annual_opex_delta=-cut * 1600.0 * 365.0,
                )
            )
        return out

    def review(self, action: ProposedAction, observation: Observation) -> Verdict:
        """Approve or veto another agent's proposal on financial grounds."""
        profit = observation.metrics.get("profit", 0.0)
        added = action.estimated_annual_opex_delta

        if added <= 0:
            return Verdict(True, "No additional operating cost.")

        if profit <= 0:
            return Verdict(
                False,
                f"The network is not currently profitable, so committing "
                f"{added:,.0f} of new annual cost is not defensible yet.",
            )

        share = added / profit
        if share > OPEX_PROFIT_SHARE_LIMIT:
            return Verdict(
                False,
                f"Adds roughly {added:,.0f} of annual operating cost, which is "
                f"{share * 100:.0f}% of current annual profit - above the "
                f"{OPEX_PROFIT_SHARE_LIMIT * 100:.0f}% limit.",
            )
        return Verdict(
            True,
            f"Adds about {added:,.0f} of annual cost, {share * 100:.0f}% of current profit, "
            f"which is within tolerance if the service gain holds up.",
        )


_: type[Agent] = FinanceAgent

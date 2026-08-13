"""Agent orchestration.

Flow: observe the current network -> agents propose -> Finance reviews ->
every surviving proposal is SIMULATED -> results are ranked by measured profit.

The agents' opinions never appear as outcomes. Only simulated numbers do.
"""

from __future__ import annotations

from typing import Any

from app.agents.base import Observation, ProposedAction
from app.agents.finance import FinanceAgent
from app.agents.operations import OperationsAgent
from app.logging_conf import get_logger
from app.sim.montecarlo import run_monte_carlo
from app.sim.scenario import apply_changes, describe_changes
from app.sim.stats import paired_probability_of_improvement
from app.sim.types import DEFAULT_PARAMS, NetworkSpec

log = get_logger(__name__)

MEASURED_FIELDS = (
    "total_cost",
    "revenue",
    "profit",
    "average_delivery_time",
    "late_delivery_rate",
    "service_level",
    "vehicle_utilization",
)
LOWER_IS_BETTER = {"total_cost", "average_delivery_time", "late_delivery_rate"}


def _summarise(mc: Any) -> dict[str, float]:
    return {f: round(float(mc.metrics[f].mean()), 4) for f in MEASURED_FIELDS}


def run_agent_cycle(
    spec: NetworkSpec,
    currency: str,
    n_runs: int = 1000,
    duration_days: int = 365,
    seed: int = 4242,
    workers: int = 1,
    executor: Any | None = None,
) -> dict[str, Any]:
    """Propose, veto, simulate and rank. Returns measured outcomes only."""
    baseline_mc = run_monte_carlo(
        spec,
        n_runs=n_runs,
        duration_days=duration_days,
        seed=seed,
        params=DEFAULT_PARAMS,
        workers=workers,
        executor=executor,
    )
    baseline = _summarise(baseline_mc)

    from app.jobs.execute import per_warehouse_summary

    observation = Observation(
        spec=spec,
        metrics=baseline,
        per_warehouse=per_warehouse_summary(baseline_mc, spec),
        currency=currency,
    )

    ops = OperationsAgent()
    fin = FinanceAgent()

    proposals: list[ProposedAction] = []
    proposals.extend(ops.propose(ops.observe(observation)))
    proposals.extend(fin.propose(fin.observe(observation)))

    results: list[dict[str, Any]] = []
    for action in proposals:
        verdict = fin.review(action, observation)

        entry: dict[str, Any] = {
            "agent": action.agent,
            "goal": ops.goal if action.agent == ops.name else fin.goal,
            "title": action.title,
            "rationale": action.rationale,
            "changes": [c.model_dump() for c in action.changes],
            "change_text": describe_changes(action.changes),
            "finance_verdict": "approved" if verdict.approved else "vetoed",
            "finance_reason": verdict.reason,
            "measured": None,
            "delta_vs_baseline": None,
        }

        if not verdict.approved:
            results.append(entry)
            continue

        try:
            candidate = apply_changes(spec, action.changes)
        except ValueError as exc:
            entry["finance_verdict"] = "vetoed"
            entry["finance_reason"] = f"Not applicable to this network: {exc}"
            results.append(entry)
            continue

        # Same seed as the baseline => common random numbers => paired result.
        mc = run_monte_carlo(
            candidate,
            n_runs=n_runs,
            duration_days=duration_days,
            seed=seed,
            params=DEFAULT_PARAMS,
            workers=workers,
            executor=executor,
        )
        measured = _summarise(mc)
        entry["measured"] = measured
        entry["delta_vs_baseline"] = {
            f: round(measured[f] - baseline[f], 4) for f in MEASURED_FIELDS
        }
        entry["probability_profit_improves"] = round(
            paired_probability_of_improvement(
                mc.metrics["profit"], baseline_mc.metrics["profit"]
            ),
            4,
        )
        results.append(entry)

    # Rank on simulated profit, not on how confident an agent sounded.
    measured_entries = [r for r in results if r.get("measured")]
    measured_entries.sort(key=lambda r: -r["measured"]["profit"])
    for i, r in enumerate(measured_entries, start=1):
        r["rank"] = i

    return {
        "baseline": baseline,
        "currency": currency,
        "proposals": results,
        "runs_per_proposal": n_runs,
        "note": (
            "Every approved proposal was simulated against the same random futures as the "
            "baseline. Rankings come from measured results, not from the agents."
        ),
    }

"""Demo calibration gate (M5) and agent tests (M9)."""

from __future__ import annotations

import pytest

from app.seed.calibration import (
    GAZIPUR_MUST_IMPROVE,
    check,
    demo_spec,
    gazipur_spec,
    measure,
)
from app.agents.base import Observation, ProposedAction
from app.sim.types import DEFAULT_PARAMS


def test_demo_baseline_meets_acceptance_bands():
    metrics = measure(demo_spec(), runs=300, days=365, seed=7)
    problems = check(metrics)
    assert problems == [], f"Calibration failed:\n" + "\n".join(
        f"  ! {p}" for p in problems
    )


def test_gazipur_scenario_honestly_improves_outcomes():
    """The flagship demo must win because the engine says so.

    If this fails, fix the demo data or the documented model assumptions --
    never flatten the result.
    """
    base = measure(demo_spec(), runs=300, days=365, seed=7)
    gazi = measure(gazipur_spec(), runs=300, days=365, seed=7)

    for metric, direction in GAZIPUR_MUST_IMPROVE.items():
        low_is_better = metric in {"total_cost", "average_delivery_time", "late_delivery_rate"}
        if direction == "lower":
            assert gazi[metric] < base[metric], f"{metric} should fall with Gazipur DC"
        elif direction == "higher":
            assert gazi[metric] > base[metric], f"{metric} should rise with Gazipur DC"


@pytest.mark.parametrize("seed", [1, 42, 2024])
def test_gazipur_outcome_is_stable_across_seeds(seed):
    base = measure(demo_spec(), runs=200, days=365, seed=seed)
    gazi = measure(gazipur_spec(), runs=200, days=365, seed=seed)
    # Profit should improve on every seed, not by luck of one draw.
    assert gazi["profit"] > base["profit"]


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


def test_agent_cycle_proposes_and_simulates():
    from app.agents.orchestrator import run_agent_cycle

    spec = demo_spec()
    out = run_agent_cycle(
        spec,
        currency="BDT",
        n_runs=200,
        duration_days=365,
        workers=1,
    )
    assert "baseline" in out
    assert out["proposals"]
    assert any(p["measured"] for p in out["proposals"]) or all(
        p["finance_verdict"] == "vetoed" for p in out["proposals"]
    )


def test_finance_agent_vetoes_oversized_spend():
    from app.agents.base import Observation, ProposedAction
    from app.agents.finance import FinanceAgent
    from app.schemas.changes import AddVehicles

    fin = FinanceAgent()
    obs = Observation(
        spec=demo_spec(),
        metrics={"profit": 5_000_000.0, "vehicle_utilization": 0.9, "service_level": 0.95},
        per_warehouse=[],
        currency="BDT",
    )
    huge = ProposedAction(
        agent="Operations Agent",
        title="Add 50 vehicles",
        rationale="test",
        changes=[AddVehicles(count=50, capacity=260.0)],
        estimated_annual_opex_delta=50 * 1600 * 365,
    )
    verdict = fin.review(huge, obs)
    assert not verdict.approved


def test_operations_agent_fires_when_service_poor():
    from app.agents.operations import OperationsAgent

    ops = OperationsAgent()
    obs = Observation(
        spec=demo_spec(),
        metrics={
            "late_delivery_rate": 0.20,
            "vehicle_utilization": 0.85,
            "service_level": 0.93,
        },
        per_warehouse=[{"warehouse": "Dhaka", "lost_units": 5000.0, "capacity": 38000.0}],
        currency="BDT",
    )
    actions = ops.propose(obs)
    assert actions, "Operations agent should propose when service is poor"

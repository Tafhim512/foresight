"""Agent endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agents.finance import FinanceAgent
from app.agents.operations import OperationsAgent
from app.agents.orchestrator import run_agent_cycle
from app.config import settings
from app.db import get_db
from app.models import Business, Scenario
from app.schemas import AgentProposeRequest

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("/roster")
def roster() -> dict[str, Any]:
    """The agents in this build, and what each is allowed to do."""
    agents = [OperationsAgent(), FinanceAgent()]
    return {
        "agents": [
            {
                "name": a.name,
                "goal": a.goal,
                "constraints": list(a.constraints),
                "available_actions": list(a.available_actions),
            }
            for a in agents
        ],
        "note": (
            "Agents only propose. Every approved proposal is run through the simulation "
            "engine before any outcome is shown."
        ),
    }


@router.post("/propose")
def propose(payload: AgentProposeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Have the agents propose changes, then simulate each one."""
    from app.jobs.execute import build_spec_for_scenario
    from app.jobs.runner import get_executor

    biz = db.get(Business, payload.business_id)
    if biz is None:
        raise HTTPException(status_code=404, detail="Business not found")

    baseline = (
        db.query(Scenario)
        .filter(Scenario.business_id == biz.id, Scenario.is_baseline.is_(True))
        .first()
    )
    if baseline is None:
        raise HTTPException(status_code=400, detail="Business has no baseline scenario.")

    spec = build_spec_for_scenario(db, baseline)
    return run_agent_cycle(
        spec,
        currency=biz.currency,
        n_runs=payload.number_of_runs,
        duration_days=payload.duration_days,
        workers=settings.sim_workers,
        executor=get_executor(),
    )

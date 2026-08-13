"""Scenario and simulation-run endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.jobs.runner import dispatch_run, request_cancel
from app.models import Business, Scenario, SimulationResult, SimulationRun
from app.schemas import (
    MetricStats,
    ResultOut,
    RunCreate,
    RunOut,
    RunStatusOut,
    ScenarioCreate,
    ScenarioOut,
)
from app.sim.scenario import describe_changes, parse_changes

router = APIRouter(prefix="/api", tags=["simulation"])


def _baseline_for(db: Session, business_id: str) -> Scenario | None:
    return (
        db.query(Scenario)
        .filter(Scenario.business_id == business_id, Scenario.is_baseline.is_(True))
        .first()
    )


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


@router.get("/scenarios", response_model=list[ScenarioOut])
def list_scenarios(
    business_id: str = Query(...), db: Session = Depends(get_db)
) -> list[Scenario]:
    return (
        db.query(Scenario)
        .filter(Scenario.business_id == business_id)
        .order_by(Scenario.created_at.desc())
        .all()
    )


@router.post("/scenarios", response_model=ScenarioOut, status_code=201)
def create_scenario(payload: ScenarioCreate, db: Session = Depends(get_db)) -> Scenario:
    """Create a scenario from a validated list of changes.

    The change list is re-validated and dry-run against the current network so
    an impossible scenario (closing the last warehouse, renaming a site that
    does not exist) is rejected now rather than at simulation time.
    """
    biz = db.get(Business, payload.business_id)
    if biz is None:
        raise HTTPException(status_code=404, detail="Business not found")

    from app.jobs.execute import build_spec_for_scenario
    from app.sim.scenario import apply_changes

    baseline = _baseline_for(db, biz.id)
    if baseline is None:
        raise HTTPException(status_code=400, detail="Business has no baseline scenario.")

    try:
        base = build_spec_for_scenario(db, baseline)
        apply_changes(base, payload.changes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    scenario = Scenario(
        business_id=biz.id,
        name=payload.name,
        description=payload.description,
        base_configuration={},
        changes=[c.model_dump() for c in payload.changes],
        is_baseline=False,
        source=payload.source,
    )
    db.add(scenario)
    db.commit()
    db.refresh(scenario)
    return scenario


@router.get("/scenarios/{scenario_id}", response_model=ScenarioOut)
def get_scenario(scenario_id: str, db: Session = Depends(get_db)) -> Scenario:
    s = db.get(Scenario, scenario_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Scenario not found")
    return s


@router.delete("/scenarios/{scenario_id}", status_code=204, response_class=Response)
def delete_scenario(scenario_id: str, db: Session = Depends(get_db)):
    s = db.get(Scenario, scenario_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Scenario not found")
    if s.is_baseline:
        raise HTTPException(status_code=400, detail="The baseline scenario cannot be deleted.")
    db.delete(s)
    db.commit()


@router.get("/scenarios/{scenario_id}/summary")
def scenario_summary(scenario_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(Scenario, scenario_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Scenario not found")
    return {
        "id": s.id,
        "name": s.name,
        "description": s.description,
        "is_baseline": s.is_baseline,
        "changes": s.changes,
        "change_text": describe_changes(parse_changes(s.changes or [])),
    }


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


@router.post("/runs", response_model=RunOut, status_code=202)
def create_run(payload: RunCreate, db: Session = Depends(get_db)) -> SimulationRun:
    """Queue a Monte Carlo simulation.

    Returns immediately with a run id; poll `/api/runs/{id}/status` for
    progress.  Nothing is computed on the request thread.
    """
    scenario = db.get(Scenario, payload.scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail="Scenario not found")
    if payload.number_of_runs > settings.max_runs:
        raise HTTPException(
            status_code=400,
            detail=f"number_of_runs exceeds the configured maximum of {settings.max_runs}.",
        )

    baseline = _baseline_for(db, scenario.business_id)
    compare = payload.compare_to_baseline and baseline is not None and not scenario.is_baseline

    run = SimulationRun(
        scenario_id=scenario.id,
        baseline_scenario_id=baseline.id if compare else None,
        number_of_runs=payload.number_of_runs,
        duration_days=payload.duration_days,
        seed=payload.seed,
        status="queued",
        completed_runs=0,
        kind=payload.kind,
        label=payload.label or scenario.name,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    dispatch_run(run.id)
    return run


@router.get("/runs", response_model=list[RunOut])
def list_runs(
    business_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[SimulationRun]:
    q = db.query(SimulationRun)
    if business_id:
        q = q.join(Scenario, Scenario.id == SimulationRun.scenario_id).filter(
            Scenario.business_id == business_id
        )
    return q.order_by(SimulationRun.created_at.desc()).limit(limit).all()


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: str, db: Session = Depends(get_db)) -> SimulationRun:
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.get("/runs/{run_id}/status", response_model=RunStatusOut)
def get_run_status(run_id: str, db: Session = Depends(get_db)) -> RunStatusOut:
    """Lightweight polling endpoint for the simulation progress screen."""
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    scenario = db.get(Scenario, run.scenario_id)
    return RunStatusOut(
        id=run.id,
        status=run.status,
        completed_runs=run.completed_runs,
        number_of_runs=run.number_of_runs,
        progress=round(run.completed_runs / max(run.number_of_runs, 1), 4),
        error=run.error,
        scenario_name=scenario.name if scenario else "",
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: str, db: Session = Depends(get_db)) -> SimulationRun:
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status in ("completed", "failed", "cancelled"):
        return run
    request_cancel(run_id)
    return run


@router.get("/runs/{run_id}/results", response_model=ResultOut)
def get_results(
    run_id: str,
    include_raw: bool = Query(default=False, description="Include full per-run arrays"),
    db: Session = Depends(get_db),
) -> ResultOut:
    """Aggregated statistics for a completed run."""
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status != "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Run is '{run.status}', results are not available yet.",
        )
    result = db.query(SimulationResult).filter(SimulationResult.run_id == run_id).first()
    if result is None:
        raise HTTPException(status_code=404, detail="Result not found")

    scenario = db.get(Scenario, run.scenario_id)
    business = db.get(Business, scenario.business_id) if scenario else None

    metrics = {k: MetricStats(**v) for k, v in (result.percentiles or {}).items()}
    summary = {
        "total_cost": result.total_cost,
        "revenue": result.revenue,
        "profit": result.profit,
        "average_delivery_time": result.average_delivery_time,
        "late_delivery_rate": result.late_delivery_rate,
        "inventory_utilization": result.inventory_utilization,
        "vehicle_utilization": result.vehicle_utilization,
        "service_level": result.service_level,
        "stockout_rate": result.stockout_rate,
        "probability_of_loss": (result.risk or {})
        .get("worst_decile", {})
        .get("probability_of_loss", 0.0),
    }
    # Probability of loss comes from the warnings block, computed from runs.
    for w in (result.risk or {}).get("warnings", []):
        if w.get("kind") == "financial":
            summary["probability_of_loss"] = w.get("share_of_runs", 0.0)

    net = dict(result.network_summary or {})
    baseline_summary = net.pop("baseline_summary", None)
    # Customers are kept so the network map can plot assignments.

    return ResultOut(
        run=RunOut.model_validate(run),
        scenario=ScenarioOut.model_validate(scenario),
        currency=business.currency if business else "USD",
        metrics=metrics,
        summary=summary,
        percentiles=result.percentiles or {},
        histograms=result.distributions or {},
        per_warehouse=result.per_warehouse or [],
        drivers=result.drivers or {},
        risk=result.risk or {},
        comparison=result.comparison,
        network_summary=net,
        baseline_summary=baseline_summary,
    )


@router.get("/runs/{run_id}/network")
def get_run_network(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Full geographic detail for the map, including customer assignments."""
    result = db.query(SimulationResult).filter(SimulationResult.run_id == run_id).first()
    if result is None:
        raise HTTPException(status_code=404, detail="Result not found")
    net = dict(result.network_summary or {})
    net.pop("baseline_summary", None)
    return net

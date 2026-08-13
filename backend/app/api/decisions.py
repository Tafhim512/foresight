"""Decisions: the proactive, simulation-backed decision product.

Two entry points:
  * `POST /api/decisions/prepare` - turn a decision description + proposed change
    into the assumptions and readiness the user must review BEFORE anything is
    simulated.  No numbers are computed yet.
  * `POST /api/decisions/analyze` - persist the decision, run the full analysis
    job (verdict, alternatives, sensitivity, boundaries) in the background, and
    return an id to poll.

Plus the retained loop: save a decision and record actual outcomes later for an
honest predicted-vs-actual comparison.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db, session_scope
from app.decide.assumptions import build_assumptions, summarise_classes
from app.decide.economics import economics_of, params_for_business, params_overrides_from_assumptions
from app.decide.readiness import assess_readiness
from app.decide.signals import detect_signals
from app.jobs.analysis import dispatch_analysis
from app.jobs.runner import get_executor
from app.models import (
    ActualOutcome,
    Business,
    Decision,
    DecisionAnalysis,
    DecisionAlert,
    SimulationResult,
    SimulationRun,
)
from app.sim.montecarlo import run_monte_carlo
from app.sim.scenario import base_spec, parse_changes
from app.schemas import (
    ActualCreate,
    ActualOut,
    AnalysisOut,
    AnalysisStatusOut,
    DecisionAnalyzeRequest,
    DecisionCreate,
    DecisionOut,
    DecisionPrepareRequest,
    DecisionPrepareResponse,
)
from app.sim.scenario import describe_changes, parse_changes
from app.sim.types import SimParams

router = APIRouter(prefix="/api/decisions", tags=["decisions"])

_PREDICTED_KEYS = ("total_cost", "profit", "average_delivery_time", "late_delivery_rate")
_KEY_TO_ACTUAL = {
    "total_cost": "cost",
    "profit": "profit",
    "average_delivery_time": "delivery_time",
    "late_delivery_rate": "late_rate",
}


def _get_decision(db: Session, decision_id: str) -> Decision:
    d = db.get(Decision, decision_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Decision not found")
    return d


def _load_entities(db: Session, business_id: str):
    from app.models import Customer, Vehicle, Warehouse

    biz = db.get(Business, business_id)
    if biz is None:
        raise HTTPException(status_code=404, detail="Business not found")
    warehouses = db.query(Warehouse).filter(Warehouse.business_id == business_id).all()
    customers = db.query(Customer).filter(Customer.business_id == business_id).all()
    vehicles = db.query(Vehicle).filter(Vehicle.business_id == business_id).all()
    return biz, warehouses, customers, vehicles


def _predicted_summary(run_id: str | None, analysis_id: str | None, db: Session) -> dict[str, float] | None:
    if analysis_id:
        a = db.get(DecisionAnalysis, analysis_id)
        if a is not None and a.proposed:
            return {
                _KEY_TO_ACTUAL[k]: float(a.proposed.get(k))
                for k in _PREDICTED_KEYS
                if k in a.proposed
            }
    if run_id:
        res = db.query(SimulationResult).filter(SimulationResult.run_id == run_id).first()
        if res is None:
            return None
        return {
            _KEY_TO_ACTUAL[k]: float(getattr(res, k))
            for k in _PREDICTED_KEYS
        }
    return None


def _actual_summary(decision_id: str, db: Session) -> dict[str, float] | None:
    ao = (
        db.query(ActualOutcome)
        .filter(ActualOutcome.decision_id == decision_id)
        .order_by(ActualOutcome.recorded_at.desc())
        .first()
    )
    if ao is None:
        return None
    out: dict[str, float] = {}
    for k in ("recorded_cost", "recorded_profit", "recorded_delivery_time", "recorded_late_rate"):
        v = getattr(ao, k)
        if v is not None:
            out[k.replace("recorded_", "")] = float(v)
    return out or None


def _error_pct(predicted: dict[str, float] | None, actual: dict[str, float] | None) -> dict[str, float] | None:
    if not predicted or not actual:
        return None
    out: dict[str, float] = {}
    for key in ("cost", "profit", "delivery_time", "late_rate"):
        p = predicted.get(key)
        a = actual.get(key)
        if p not in (None, 0) and a is not None:
            out[key] = round((a - p) / abs(p) * 100.0, 1)
    return out or None


# ---------------------------------------------------------------------------
# Decide flow
# ---------------------------------------------------------------------------


@router.post("/prepare", response_model=DecisionPrepareResponse)
def prepare_decision(payload: DecisionPrepareRequest, db: Session = Depends(get_db)) -> DecisionPrepareResponse:
    """Build the assumption set and readiness for review - no simulation yet."""
    biz, warehouses, customers, vehicles = _load_entities(db, payload.business_id)

    changes = payload.changes or []
    assumptions = build_assumptions(biz, warehouses, customers, vehicles, changes)
    # If the caller handed back edited assumptions, fold them into the changes.
    effective_changes = changes
    if payload.assumptions:
        from app.decide.assumptions import apply_assumption_edits

        effective_changes, _overrides = apply_assumption_edits(changes, payload.assumptions)
        assumptions = payload.assumptions

    overrides = params_overrides_from_assumptions(assumptions)
    params = params_for_business(biz, overrides)
    readiness = assess_readiness(biz, warehouses, customers, vehicles, assumptions)

    try:
        change_text = describe_changes(parse_changes(effective_changes))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return DecisionPrepareResponse(
        business_id=payload.business_id,
        decision_kind=payload.decision_kind,
        assumptions=assumptions,
        assumption_classes=summarise_classes(assumptions),
        economics=economics_of(biz),
        readiness=readiness,
        params_preview=params.as_dict(),
        change_text=change_text,
    )


@router.post("/analyze", status_code=202)
def analyze_decision(payload: DecisionAnalyzeRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Persist the decision and run the full analysis in the background."""
    biz, warehouses, customers, vehicles = _load_entities(db, payload.business_id)

    changes = payload.changes or []
    # Validate the proposed changes build a real network before committing.
    try:
        from app.sim.scenario import apply_changes, base_spec

        apply_changes(base_spec(biz, warehouses, customers, vehicles), parse_changes(changes))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Resolve assumptions and fold edits into the final changes + economics.
    if payload.assumptions:
        from app.decide.assumptions import apply_assumption_edits

        final_changes, econ_overrides = apply_assumption_edits(changes, payload.assumptions)
        assumptions = payload.assumptions
    else:
        final_changes = changes
        econ_overrides = {}
        assumptions = build_assumptions(biz, warehouses, customers, vehicles, changes)

    params = params_for_business(biz, econ_overrides)
    readiness = assess_readiness(biz, warehouses, customers, vehicles, assumptions)

    analysis = DecisionAnalysis(
        business_id=biz.id,
        question=payload.question,
        title=payload.title or _default_title(changes),
        decision_kind=payload.decision_kind,
        changes=final_changes,
        assumptions=assumptions,
        economics=params_overrides_from_assumptions(assumptions),
        params=params.as_dict(),
        readiness=readiness,
        n_runs=payload.n_runs,
        alt_runs=payload.alt_runs,
        sweep_runs=payload.sweep_runs,
        duration_days=payload.duration_days,
        seed=payload.seed,
        status="queued",
        stage="queued",
        futures_total=0,
        futures_done=0,
    )
    db.add(analysis)
    db.flush()

    decision = Decision(
        business_id=biz.id,
        analysis_id=analysis.id,
        question=payload.question,
        recommendation="Analysis pending.",
        assumptions=assumptions,
        snapshot={},
    )
    db.add(decision)
    db.flush()
    db.commit()

    dispatch_analysis(analysis.id)
    return {"analysis_id": analysis.id, "decision_id": decision.id}


def _default_title(changes: list[dict[str, Any]]) -> str:
    from app.sim.scenario import describe_changes

    try:
        text = describe_changes(parse_changes(changes))
        return "; ".join(text) if text else "Decision"
    except Exception:
        return "Decision"


@router.get("/analysis/{analysis_id}/status", response_model=AnalysisStatusOut)
def analysis_status(analysis_id: str, db: Session = Depends(get_db)) -> AnalysisStatusOut:
    a = db.get(DecisionAnalysis, analysis_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    total = a.futures_total or max(a.futures_done, 1)
    return AnalysisStatusOut(
        id=a.id,
        status=a.status,
        stage=a.stage,
        progress=round(a.futures_done / total, 4),
        futures_done=a.futures_done,
        futures_total=total,
        error=a.error,
    )


@router.get("/analysis/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: str, db: Session = Depends(get_db)) -> AnalysisOut:
    a = db.get(DecisionAnalysis, analysis_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    biz = db.get(Business, a.business_id)
    currency = biz.currency if biz else "USD"
    total = a.futures_total or max(a.futures_done, 1)
    decision = db.query(Decision).filter(Decision.analysis_id == analysis_id).first()
    return AnalysisOut(
        id=a.id,
        decision_id=decision.id if decision else None,
        business_id=a.business_id,
        question=a.question,
        title=a.title,
        decision_kind=a.decision_kind,
        status=a.status,
        stage=a.stage,
        progress=round(a.futures_done / total, 4),
        currency=currency,
        verdict=a.verdict,
        comparison=a.comparison,
        baseline=a.baseline,
        proposed=a.proposed,
        outcome_range=a.outcome_range,
        alternatives=a.alternatives,
        sensitivity=a.sensitivity,
        boundaries=a.boundaries,
        risk=a.risk,
        assumptions=a.assumptions,
        readiness=a.readiness,
        error=a.error,
    )


@router.post("/analysis/{analysis_id}/cancel", status_code=200)
def cancel_analysis(analysis_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.jobs.runner import request_cancel

    a = db.get(DecisionAnalysis, analysis_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    request_cancel(analysis_id)
    return {"analysis_id": analysis_id, "cancelled": True}


# ---------------------------------------------------------------------------
# Proactive signals
# ---------------------------------------------------------------------------


@router.post("/signals/{business_id}", status_code=202)
def scan_signals(
    business_id: str,
    n_runs: int = Query(default=1000, ge=200, le=5000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run a baseline simulation and surface the decisions it reveals.

    Returns immediately with a job token; the scan runs in the background and the
    alerts can be read from `GET /api/decisions/{business_id}/signals`.  Only one
    open alert is kept per signal kind, so re-scanning refreshes rather than
    duplicates.
    """
    biz, warehouses, customers, vehicles = _load_entities(db, business_id)
    if not warehouses or not customers or not vehicles:
        raise HTTPException(
            status_code=400,
            detail="A baseline scan needs warehouses, customers and vehicles.",
        )

    spec = base_spec(biz, warehouses, customers, vehicles)
    params = params_for_business(biz)
    executor = get_executor()

    def _run() -> None:
        try:
            mc = run_monte_carlo(
                spec,
                n_runs=n_runs,
                duration_days=365,
                seed=24680,
                params=params,
                workers=settings.sim_workers,
                chunk_size=settings.sim_chunk_size,
                executor=executor,
            )
            signals = detect_signals(spec, mc, biz.currency or "USD")
            with session_scope() as sdb:
                for sig in signals:
                    existing = (
                        sdb.query(DecisionAlert)
                        .filter(
                            DecisionAlert.business_id == business_id,
                            DecisionAlert.kind == sig.kind,
                            DecisionAlert.status == "open",
                        )
                        .first()
                    )
                    if existing is not None:
                        existing.title = sig.title
                        existing.what_changed = sig.what_changed
                        existing.why_it_matters = sig.why_it_matters
                        existing.decision_question = sig.decision_question
                        existing.options = sig.options
                        existing.evidence = sig.evidence
                        existing.severity = sig.severity
                    else:
                        sdb.add(
                            DecisionAlert(
                                business_id=business_id,
                                kind=sig.kind,
                                severity=sig.severity,
                                title=sig.title,
                                what_changed=sig.what_changed,
                                why_it_matters=sig.why_it_matters,
                                decision_question=sig.decision_question,
                                options=sig.options,
                                evidence=sig.evidence,
                                status="open",
                            )
                        )
                sdb.commit()
        except Exception:
            log.exception("Signal scan failed for business %s", business_id)

    import threading

    from app.logging_conf import get_logger

    log = get_logger(__name__)
    thread = threading.Thread(target=_run, name=f"signals-{business_id[:8]}", daemon=True)
    thread.start()
    return {"business_id": business_id, "status": "scanning"}


@router.get("/{business_id}/signals", status_code=200)
def list_signals(business_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    alerts = (
        db.query(DecisionAlert)
        .filter(DecisionAlert.business_id == business_id, DecisionAlert.status == "open")
        .order_by(DecisionAlert.created_at.desc())
        .all()
    )
    return {
        "business_id": business_id,
        "alerts": [
            {
                "id": a.id,
                "kind": a.kind,
                "severity": a.severity,
                "title": a.title,
                "what_changed": a.what_changed,
                "why_it_matters": a.why_it_matters,
                "decision_question": a.decision_question,
                "options": a.options,
                "evidence": a.evidence,
            }
            for a in alerts
        ],
    }


# ---------------------------------------------------------------------------
# Saved decisions + predicted vs actual
# ---------------------------------------------------------------------------


@router.post("", response_model=DecisionOut, status_code=201)
def create_decision(payload: DecisionCreate, db: Session = Depends(get_db)) -> Decision:
    if db.get(Business, payload.business_id) is None:
        raise HTTPException(status_code=404, detail="Business not found")
    if payload.run_id and db.get(SimulationRun, payload.run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    d = Decision(
        business_id=payload.business_id,
        run_id=payload.run_id,
        scenario_id=payload.scenario_id,
        question=payload.question,
        recommendation=payload.recommendation,
        assumptions=payload.assumptions,
    )
    db.add(d)
    db.commit()
    db.refresh(d)
    return _serialise(d, db)


@router.get("", response_model=list[DecisionOut])
def list_decisions(
    business_id: str | None = None, db: Session = Depends(get_db)
) -> list[Decision]:
    q = db.query(Decision)
    if business_id:
        q = q.filter(Decision.business_id == business_id)
    return [_serialise(d, db) for d in q.order_by(Decision.created_at.desc()).all()]


@router.get("/{decision_id}", response_model=DecisionOut)
def get_decision(decision_id: str, db: Session = Depends(get_db)) -> Decision:
    return _serialise(_get_decision(db, decision_id), db)


@router.post("/{decision_id}/actual", response_model=DecisionOut)
def record_actual(
    decision_id: str, payload: ActualCreate, db: Session = Depends(get_db)
) -> Decision:
    d = _get_decision(db, decision_id)
    ao = ActualOutcome(
        decision_id=d.id,
        run_id=d.run_id,
        recorded_cost=payload.recorded_cost,
        recorded_profit=payload.recorded_profit,
        recorded_delivery_time=payload.recorded_delivery_time,
        recorded_late_rate=payload.recorded_late_rate,
        note=payload.note,
    )
    db.add(ao)
    db.commit()
    return _serialise(d, db)


def _serialise(d: Decision, db: Session) -> dict[str, Any]:
    predicted = _predicted_summary(d.run_id, d.analysis_id, db)
    actual = _actual_summary(d.id, db)
    return {
        "id": d.id,
        "business_id": d.business_id,
        "scenario_id": d.scenario_id,
        "run_id": d.run_id,
        "analysis_id": d.analysis_id,
        "question": d.question,
        "recommendation": d.recommendation,
        "assumptions": d.assumptions,
        "created_at": d.created_at,
        "predicted": predicted,
        "actual": actual,
        "error_pct": _error_pct(predicted, actual),
    }

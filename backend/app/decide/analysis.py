"""The analysis engine behind one decision question.

This is the heart of Foresight.  Given a business, its real data, the proposed
change(s) and the assumptions in force, it:

  1. simulates the current network and the proposed network under *common random
     numbers* (so the comparison is paired and fair);
  2. classifies the profit gap with the published verdict rule;
  3. generates and simulates real alternative decisions;
  4. sweeps the assumptions and the decided number to find what changes the answer
     and where the break-even lies;
  5. reuses the existing risk model for worst-case analysis.

Every number is measured by the engine.  The function is written to run inside a
background job (see `app.jobs.analysis`) and to update progress as it goes.
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.config import settings
from app.db import SessionLocal, session_scope
from app.decide.alternatives import generate_candidates
from app.decide.assumptions import summarise_classes
from app.decide.boundaries import run_boundaries
from app.decide.economics import params_for_business
from app.decide.readiness import assess_readiness
from app.decide.sensitivity import run_sensitivity
from app.decide.verdict import build_verdict
from app.jobs import execute as execute_mod
from app.jobs.runner import get_executor, is_cancelled
from app.logging_conf import get_logger
from app.models import Business, Customer, Decision, DecisionAnalysis, Scenario, Vehicle, Warehouse
from app.sim import risk as risk_mod
from app.sim.montecarlo import run_monte_carlo
from app.sim.scenario import apply_changes, base_spec, parse_changes
from app.sim.types import DEFAULT_PARAMS, SimParams

log = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _set_stage(analysis_id: str, stage: str, **fields: Any) -> None:
    try:
        with session_scope() as db:
            a = db.get(DecisionAnalysis, analysis_id)
            if a is None:
                return
            a.stage = stage
            for k, v in fields.items():
                setattr(a, k, v)
    except Exception:  # pragma: no cover - must never kill a job
        log.warning("Failed to persist stage for analysis %s", analysis_id, exc_info=True)


def _set_done(analysis_id: str, done: int, total: int) -> None:
    try:
        with session_scope() as db:
            a = db.get(DecisionAnalysis, analysis_id)
            if a is None:
                return
            a.futures_done = min(max(done, 0), total)
    except Exception:  # pragma: no cover
        log.warning("Failed to persist progress for analysis %s", analysis_id, exc_info=True)


def _reconstruct_params(analysis: DecisionAnalysis) -> SimParams:
    if analysis.params:
        valid = {k: v for k, v in analysis.params.items() if k in SimParams.__dataclass_fields__}
        if valid:
            try:
                return SimParams(**valid)
            except Exception:
                pass
    return DEFAULT_PARAMS


def run_analysis(analysis_id: str) -> None:
    """Execute the full analysis and persist the measured result.

    All database access happens up front (one session) and is converted into
    plain dataclasses before the session closes, so the heavy simulation work -
    which runs in worker processes and may take seconds - never touches a
    detached ORM object.
    """
    # Gather everything from the database inside one session, then keep the
    # loaded ORM objects usable after the session closes (expire_on_commit=False)
    # so the heavy simulation never touches a detached instance.
    db = SessionLocal()
    db.expire_on_commit = False
    try:
        analysis = db.get(DecisionAnalysis, analysis_id)
        if analysis is None:
            return
        business = db.get(Business, analysis.business_id)
        if business is None:
            return
        warehouses = db.query(Warehouse).filter(Warehouse.business_id == analysis.business_id).all()
        customers = db.query(Customer).filter(Customer.business_id == analysis.business_id).all()
        vehicles = db.query(Vehicle).filter(Vehicle.business_id == analysis.business_id).all()

        analysis.status = "running"
        analysis.started_at = _utcnow()
        analysis.stage = "simulating baseline"
        db.commit()

        base = base_spec(business, warehouses, customers, vehicles)
        params = _reconstruct_params(analysis)
        currency = business.currency or "USD"
        changes = analysis.changes or []
        assumptions = analysis.assumptions or []
    finally:
        db.close()

    if not base.warehouses:
        _fail(analysis_id, "The current network has no warehouses to simulate.")
        return

    # External shocks are expressed as a change applied on top of the baseline.
    try:
        proposed = apply_changes(base, parse_changes(changes)) if changes else base
    except ValueError as exc:
        _fail(analysis_id, f"Could not build the scenario: {exc}")
        return

    readiness = assess_readiness(business, warehouses, customers, vehicles, assumptions)
    assumption_classes = summarise_classes(assumptions)

    executor = get_executor()
    state = {"done": 0}
    total_estimate = analysis.n_runs * 2 + analysis.alt_runs * 2 + analysis.sweep_runs * 12 + analysis.sweep_runs * 12

    def sim(spec: SimParams, p: SimParams, n_runs: int, seed: int):
        before = state["done"]
        mc = run_monte_carlo(
            spec,
            n_runs=n_runs,
            duration_days=analysis.duration_days,
            seed=seed,
            params=p,
            workers=settings.sim_workers,
            chunk_size=settings.sim_chunk_size,
            executor=executor,
            progress=lambda d: _set_done(analysis_id, before + min(d, n_runs), total_estimate),
            should_cancel=lambda: is_cancelled(analysis_id),
        )
        state["done"] += n_runs
        _set_done(analysis_id, state["done"], total_estimate)
        return mc

    seed = analysis.seed

    # ---- Baseline (current network) ----
    baseline_mc = sim(base, params, analysis.n_runs, seed)
    if is_cancelled(analysis_id):
        _cancel(analysis_id)
        return

    # ---- Proposed (with the change) - same seed => paired ----
    _set_stage(analysis_id, "simulating proposed")
    proposed_mc = sim(proposed, params, analysis.n_runs, seed)
    if is_cancelled(analysis_id):
        _cancel(analysis_id)
        return

    n = min(baseline_mc.n_runs, proposed_mc.n_runs)
    profit_delta = proposed_mc.metrics["profit"][:n] - baseline_mc.metrics["profit"][:n]
    comparison = execute_mod.build_comparison(proposed_mc, baseline_mc)
    baseline_mean_profit = float(baseline_mc.metrics["profit"].mean())

    assumptions = analysis.assumptions or []
    assumption_classes = summarise_classes(assumptions)
    readiness = assess_readiness(business, warehouses, customers, vehicles, assumptions)

    # ---- Verdict ----
    _set_stage(analysis_id, "computing verdict")
    risk = risk_mod.build_risk_report(proposed_mc, baseline_mc)
    involves_capex = any(
        c.get("type") in ("add_warehouse", "add_vehicles") for c in changes
    )
    verdict = build_verdict(
        question=analysis.question,
        title=analysis.title,
        profit_delta=profit_delta,
        comparison_rows=comparison["rows"],
        currency=currency,
        readiness=readiness,
        assumption_classes=assumption_classes,
        risk_warnings=risk.get("warnings", []),
        involves_capex=involves_capex,
        decision_kind=analysis.decision_kind,
    )

    # ---- Alternatives ----
    _set_stage(analysis_id, "simulating alternatives")
    primary_kind = changes[0].get("type", "") if changes else ""
    candidates = generate_candidates(
        base_spec=base, changes=changes, primary_kind=primary_kind, business_currency=currency
    )
    alt_results: list[dict[str, Any]] = []
    for cand in candidates:
        if not cand.changes:
            # do-nothing / no-change: it IS the baseline.
            alt_results.append(
                {
                    "key": cand.key,
                    "label": cand.label,
                    "kind": cand.kind,
                    "rationale": cand.rationale,
                    "involves_capex": cand.involves_capex,
                    "profit_delta_mean": 0.0,
                    "probability_better_than_today": 0.5,
                    "is_baseline": True,
                    "metrics": _summary_block(baseline_mc),
                }
            )
            continue
        try:
            spec = apply_changes(base, parse_changes(cand.changes))
        except ValueError as exc:
            alt_results.append(
                {
                    "key": cand.key,
                    "label": cand.label,
                    "kind": cand.kind,
                    "rationale": cand.rationale,
                    "involves_capex": cand.involves_capex,
                    "error": str(exc),
                }
            )
            continue
        mc = sim(spec, params, analysis.alt_runs, seed + abs(hash(cand.key)) % 100000)
        d = float(mc.metrics["profit"].mean()) - baseline_mean_profit
        p_better = float((mc.metrics["profit"].mean() > baseline_mean_profit))
        alt_results.append(
            {
                "key": cand.key,
                "label": cand.label,
                "kind": cand.kind,
                "rationale": cand.rationale,
                "involves_capex": cand.involves_capex,
                "profit_delta_mean": round(d, 2),
                "probability_better_than_today": round(p_better, 4),
                "is_baseline": False,
                "metrics": _summary_block(mc),
            }
        )

    # ---- Sensitivity (assumption sweeps) ----
    _set_stage(analysis_id, "sweeping assumptions")
    sensitivity = run_sensitivity(
        proposed_spec=proposed,
        base_spec=base,
        params=params,
        baseline_mean_profit=baseline_mean_profit,
        assumptions=assumptions,
        changes=changes,
        sim=sim,
        n_runs=analysis.sweep_runs,
        seed=seed + 777,
    )

    # ---- Decision boundaries ----
    _set_stage(analysis_id, "finding break-even")
    boundaries = run_boundaries(
        base_spec=base,
        params=params,
        baseline_mean_profit=baseline_mean_profit,
        changes=changes,
        sim=sim,
        n_runs=analysis.sweep_runs,
        seed=seed + 1313,
    )

    # ---- Persist ----
    _set_stage(analysis_id, "writing report")
    with session_scope() as db:
        a = db.get(DecisionAnalysis, analysis_id)
        if a is None:
            return
        a.status = "completed"
        a.stage = "done"
        a.futures_done = a.futures_total or state["done"]
        a.completed_at = _utcnow()
        a.verdict = verdict
        a.baseline = _summary_block(baseline_mc)
        a.proposed = _summary_block(proposed_mc)
        a.comparison = comparison
        a.outcome_range = _outcome_range(profit_delta, baseline_mc, proposed_mc)
        a.alternatives = alt_results
        a.sensitivity = sensitivity
        a.boundaries = boundaries
        a.risk = risk
        a.readiness = readiness
        a.futures_total = state["done"]
        db.flush()

        # Update the linked decision record with the recommendation.
        dec = db.query(Decision).filter(Decision.analysis_id == analysis_id).first()
        if dec is not None:
                dec.recommendation = (
                    f"{verdict['answer']}\n\n{verdict['headline']}"
                    + ("\n\nCautions:\n- " + "\n- ".join(verdict["cautions"]) if verdict["cautions"] else "")
                )
                dec.snapshot = {
                    "verdict": verdict,
                    "comparison": comparison,
                    "alternatives": alt_results,
                    "sensitivity": sensitivity,
                    "boundaries": boundaries,
                    "risk": risk,
                    "assumptions": assumptions,
                    "readiness": readiness,
                    "currency": currency,
                    "n_runs": analysis.n_runs,
                    "duration_days": analysis.duration_days,
                    "generated_at": _utcnow().isoformat(),
                }

    log.info("Analysis %s completed", analysis_id[:8])


def _summary_block(mc: Any) -> dict[str, Any]:
    fields = (
        "total_cost",
        "revenue",
        "profit",
        "average_delivery_time",
        "late_delivery_rate",
        "inventory_utilization",
        "vehicle_utilization",
        "service_level",
        "stockout_rate",
    )
    return {f: round(float(mc.metrics[f].mean()), 4) for f in fields}


def _outcome_range(profit_delta: np.ndarray, baseline_mc: Any, proposed_mc: Any) -> dict[str, Any]:
    cost_delta = (
        proposed_mc.metrics["total_cost"][: len(profit_delta)]
        - baseline_mc.metrics["total_cost"][: len(profit_delta)]
    )
    return {
        "profit": {
            "mean": round(float(profit_delta.mean()), 2),
            "p10": round(float(np.percentile(profit_delta, 10)), 2),
            "p90": round(float(np.percentile(profit_delta, 90)), 2),
            "worst": round(float(profit_delta.min()), 2),
            "best": round(float(profit_delta.max()), 2),
        },
        "cost": {
            "mean": round(float(cost_delta.mean()), 2),
            "p10": round(float(np.percentile(cost_delta, 10)), 2),
            "p90": round(float(np.percentile(cost_delta, 90)), 2),
        },
    }


def _fail(analysis_id: str, error: str) -> None:
    with session_scope() as db:
        a = db.get(DecisionAnalysis, analysis_id)
        if a is None:
            return
        a.status = "failed"
        a.stage = "failed"
        a.error = error[:4000]
        a.completed_at = _utcnow()
    log.error("Analysis %s failed: %s", analysis_id[:8], error)


def _cancel(analysis_id: str) -> None:
    with session_scope() as db:
        a = db.get(DecisionAnalysis, analysis_id)
        if a is None:
            return
        a.status = "cancelled"
        a.stage = "cancelled"
        a.completed_at = _utcnow()
    log.info("Analysis %s cancelled", analysis_id[:8])

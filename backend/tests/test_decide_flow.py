"""End-to-end test of the decision-analysis pipeline.

Seeds the demo business, builds a real "open a warehouse" decision, runs the
full analysis synchronously with small run counts, and asserts that every
section the product promises is actually produced from the engine - verdict,
comparison, alternatives, sensitivity, boundaries, risk - and that the verdict
rule fires correctly.
"""

from __future__ import annotations

import pytest

from app.db import session_scope
from app.decide.analysis import run_analysis
from app.models import Business, Customer, Decision, DecisionAnalysis, Vehicle, Warehouse
from app.seed.demo import seed_demo
from app.sim.scenario import base_spec


def _round_trip(biz_id: str, db):
    return (
        db.query(Warehouse).filter(Warehouse.business_id == biz_id).all(),
        db.query(Customer).filter(Customer.business_id == biz_id).all(),
        db.query(Vehicle).filter(Vehicle.business_id == biz_id).all(),
    )


def test_full_analysis_pipeline():
    with session_scope() as db:
        biz = seed_demo(db, force=True)

        changes = [
            {
                "type": "add_warehouse",
                "name": "Gazipur Site",
                "latitude": 23.9999,
                "longitude": 90.4203,
                "capacity": 20000.0,
                "operating_cost": 300000.0,
                "initial_inventory_ratio": 0.6,
            }
        ]

        analysis = DecisionAnalysis(
            business_id=biz.id,
            question="Should we open a warehouse in Gazipur?",
            title="Open Gazipur warehouse",
            decision_kind="network_change",
            changes=changes,
            assumptions=[],
            economics={},
            params={},
            readiness={},
            n_runs=400,
            alt_runs=200,
            sweep_runs=150,
            duration_days=365,
            seed=12345,
            status="queued",
            stage="queued",
        )
        db.add(analysis)
        db.flush()
        decision = Decision(
            business_id=biz.id,
            analysis_id=analysis.id,
            question=analysis.question,
            recommendation="pending",
            assumptions=[],
            snapshot={},
        )
        db.add(decision)
        db.commit()
        analysis_id = analysis.id

    run_analysis(analysis_id)

    with session_scope() as db:
        a = db.get(DecisionAnalysis, analysis_id)
        assert a.status == "completed", a.error
        assert a.verdict and a.verdict.get("label")
        assert a.comparison and a.comparison.get("rows")
        assert a.baseline and a.proposed
        assert a.outcome_range and "profit" in a.outcome_range
        assert len(a.alternatives) >= 1
        assert isinstance(a.sensitivity, list)
        assert isinstance(a.boundaries, list)
        assert a.risk and "warnings" in a.risk

        # Verdict rule must be internally consistent.
        v = a.verdict
        assert "mean" in v["profit_delta"]
        assert 0.0 <= v["profit_delta"]["probability_of_improvement"] <= 1.0

        # Boundaries should have produced at least one swept knob for add_warehouse.
        assert len(a.boundaries) >= 1
        b0 = a.boundaries[0]
        assert b0["knob_label"] == "New site capacity"
        assert len(b0["series"]) >= 3

        # The do-nothing alternative must be present.
        kinds = {alt["key"] for alt in a.alternatives}
        assert "do_nothing" in kinds


def test_analysis_rejects_impossible_network():
    with session_scope() as db:
        biz = seed_demo(db, force=True)
        # Remove the only warehouse so the baseline is invalid.
        for w in db.query(Warehouse).filter(Warehouse.business_id == biz.id).all():
            db.delete(w)
        db.commit()

        analysis = DecisionAnalysis(
            business_id=biz.id,
            question="x",
            changes=[],
            assumptions=[],
            economics={},
            params={},
            readiness={},
            n_runs=200,
            alt_runs=100,
            sweep_runs=100,
            status="queued",
            stage="queued",
        )
        db.add(analysis)
        db.commit()
        aid = analysis.id

    run_analysis(aid)

    with session_scope() as db:
        a = db.get(DecisionAnalysis, aid)
        assert a.status == "failed"
        assert a.error

"""AI endpoints: interpret natural language, explain results."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai.explainer import explain
from app.ai.factpack import build_fact_pack
from app.ai.gazetteer import all_place_names
from app.ai.interpreter import interpret
from app.ai.provider import provider_status
from app.config import settings
from app.db import get_db
from app.models import Business, Scenario, SimulationResult, SimulationRun, Warehouse
from app.schemas import (
    AIStatus,
    ClarificationField,
    ExplainRequest,
    ExplainResponse,
    InterpretRequest,
    InterpretResponse,
)

router = APIRouter(prefix="/api/ai", tags=["ai"])

_hits: dict[str, deque[float]] = defaultdict(deque)


def _rate_limit(request: Request) -> None:
    """Simple in-memory token bucket per client address."""
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _hits[client]
    while bucket and now - bucket[0] > 60.0:
        bucket.popleft()
    if len(bucket) >= settings.ai_rate_limit_per_minute:
        raise HTTPException(status_code=429, detail="Too many AI requests; please slow down.")
    bucket.append(now)


@router.get("/status", response_model=AIStatus)
def ai_status() -> dict[str, Any]:
    """Whether an LLM is configured. The deterministic path always works."""
    return provider_status()


@router.get("/locations")
def locations() -> dict[str, Any]:
    """Locations the interpreter can place a warehouse at.

    The list is closed on purpose: coordinates are never guessed.
    """
    return {"locations": all_place_names()}


@router.post("/interpret", response_model=InterpretResponse)
def interpret_decision(
    payload: InterpretRequest, request: Request, db: Session = Depends(get_db)
) -> InterpretResponse:
    """Turn a plain-language decision into editable, validated parameters.

    Runs a real rule-based parser that needs no API key. If it cannot resolve
    the request safely it returns clarification questions rather than guessing.
    """
    _rate_limit(request)

    biz = db.get(Business, payload.business_id)
    if biz is None:
        raise HTTPException(status_code=404, detail="Business not found")

    known = [
        w.name
        for w in db.query(Warehouse).filter(Warehouse.business_id == biz.id).all()
    ]

    result = interpret(payload.text, known_warehouses=known)

    return InterpretResponse(
        understood=result.understood,
        mode="deterministic",
        mode_detail=(
            "Parsed by the built-in rule-based interpreter. "
            "Every value below is editable before you simulate."
        ),
        scenario_name=result.scenario_name,
        summary=result.summary,
        changes=[c.model_dump() for c in result.changes],
        needs_clarification=result.needs_clarification,
        clarifications=[
            ClarificationField(
                field=c.field, question=c.question, kind=c.kind, options=c.options
            )
            for c in result.clarifications
        ],
        warnings=result.warnings,
    )


@router.post("/explain", response_model=ExplainResponse)
async def explain_result(
    payload: ExplainRequest, request: Request, db: Session = Depends(get_db)
) -> ExplainResponse:
    """Explain a completed simulation using only its own measured results."""
    _rate_limit(request)

    run = db.get(SimulationRun, payload.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status != "completed":
        raise HTTPException(
            status_code=409, detail="This run has not produced results yet."
        )
    result = (
        db.query(SimulationResult).filter(SimulationResult.run_id == payload.run_id).first()
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Result not found")

    scenario = db.get(Scenario, run.scenario_id)
    business = db.get(Business, scenario.business_id) if scenario else None
    currency = business.currency if business else "USD"

    facts = build_fact_pack(result, run, scenario, currency)
    text, mode, detail = await explain(facts, payload.question)

    return ExplainResponse(text=text, mode=mode, mode_detail=detail, grounded_facts=facts)

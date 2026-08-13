"""Pydantic DTOs for the public API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.changes import ScenarioChange

# --------------------------------------------------------------------------
# Entities
# --------------------------------------------------------------------------


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class WarehouseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capacity: float = Field(gt=0, le=10_000_000)
    current_inventory: float = Field(default=0, ge=0, le=10_000_000)
    operating_cost: float = Field(default=0, ge=0, le=1_000_000_000)
    is_active: bool = True


class WarehouseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    capacity: float | None = Field(default=None, gt=0, le=10_000_000)
    current_inventory: float | None = Field(default=None, ge=0, le=10_000_000)
    operating_cost: float | None = Field(default=None, ge=0, le=1_000_000_000)
    is_active: bool | None = None


class WarehouseOut(ORMModel):
    id: str
    business_id: str
    name: str
    latitude: float
    longitude: float
    capacity: float
    current_inventory: float
    operating_cost: float
    is_active: bool


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    daily_demand: float = Field(gt=0, le=1_000_000)
    priority: int = Field(default=2, ge=1, le=3)
    region: str | None = Field(default=None, max_length=120)


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    daily_demand: float | None = Field(default=None, gt=0, le=1_000_000)
    priority: int | None = Field(default=None, ge=1, le=3)
    region: str | None = Field(default=None, max_length=120)


class CustomerOut(ORMModel):
    id: str
    business_id: str
    name: str
    latitude: float
    longitude: float
    daily_demand: float
    priority: int
    region: str | None = None


class VehicleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    capacity: float = Field(gt=0, le=1_000_000)
    operating_cost: float = Field(ge=0, le=100_000)
    speed: float = Field(gt=0, le=200)
    fixed_daily_cost: float = Field(default=0, ge=0, le=1_000_000)
    home_warehouse_id: str | None = None


class VehicleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    capacity: float | None = Field(default=None, gt=0, le=1_000_000)
    operating_cost: float | None = Field(default=None, ge=0, le=100_000)
    speed: float | None = Field(default=None, gt=0, le=200)
    fixed_daily_cost: float | None = Field(default=None, ge=0, le=1_000_000)
    home_warehouse_id: str | None = None


class VehicleOut(ORMModel):
    id: str
    business_id: str
    name: str
    capacity: float
    operating_cost: float
    speed: float
    fixed_daily_cost: float
    home_warehouse_id: str | None = None


class BusinessCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(default="USD", min_length=1, max_length=8)


class BusinessOut(ORMModel):
    id: str
    name: str
    currency: str
    is_demo: bool
    created_at: datetime


class BusinessSummary(BusinessOut):
    warehouse_count: int
    customer_count: int
    vehicle_count: int
    daily_orders: int
    daily_demand_units: float


class NetworkOut(BaseModel):
    business: BusinessOut
    warehouses: list[WarehouseOut]
    customers: list[CustomerOut]
    vehicles: list[VehicleOut]


# --------------------------------------------------------------------------
# Scenarios
# --------------------------------------------------------------------------


class ScenarioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    changes: list[ScenarioChange] = Field(default_factory=list, max_length=25)
    source: Literal["manual", "nl", "agent"] = "manual"


class ScenarioOut(ORMModel):
    id: str
    business_id: str
    name: str
    description: str
    changes: list[dict[str, Any]]
    is_baseline: bool
    source: str
    created_at: datetime


# --------------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------------


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: str = Field(min_length=1, max_length=36)
    compare_to_baseline: bool = True
    number_of_runs: int = Field(default=2000, ge=100, le=200_000)
    duration_days: int = Field(default=365, ge=30, le=730)
    seed: int = Field(default=12345, ge=0, le=2_147_483_647)
    kind: Literal["standard", "quick", "agent"] = "standard"
    label: str = Field(default="", max_length=200)


class RunOut(ORMModel):
    id: str
    scenario_id: str
    baseline_scenario_id: str | None
    number_of_runs: int
    duration_days: int
    seed: int
    status: str
    completed_runs: int
    label: str
    kind: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class RunStatusOut(BaseModel):
    id: str
    status: str
    completed_runs: int
    number_of_runs: int
    progress: float
    error: str | None = None
    scenario_name: str = ""


class MetricStats(BaseModel):
    mean: float
    median: float
    std: float
    min: float
    max: float
    p5: float
    p10: float
    p25: float
    p75: float
    p90: float
    p95: float
    # Monte Carlo sampling error only (2 x standard error of the mean).
    # This is NOT a statistical confidence interval on the real world.
    uncertainty: float


class ResultOut(BaseModel):
    run: RunOut
    scenario: ScenarioOut
    currency: str
    metrics: dict[str, MetricStats]
    summary: dict[str, float]
    percentiles: dict[str, Any]
    histograms: dict[str, Any]
    per_warehouse: list[dict[str, Any]]
    drivers: dict[str, Any]
    risk: dict[str, Any]
    comparison: dict[str, Any] | None
    network_summary: dict[str, Any]
    baseline_summary: dict[str, float] | None = None


# --------------------------------------------------------------------------
# AI
# --------------------------------------------------------------------------


class InterpretRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    text: str = Field(min_length=1, max_length=2000)


class ClarificationField(BaseModel):
    field: str
    question: str
    kind: Literal["text", "number", "location", "choice"] = "text"
    options: list[str] = Field(default_factory=list)


class InterpretResponse(BaseModel):
    understood: bool
    mode: Literal["deterministic", "llm", "llm_fallback"]
    mode_detail: str = ""
    scenario_name: str = ""
    summary: str = ""
    changes: list[dict[str, Any]] = Field(default_factory=list)
    needs_clarification: bool = False
    clarifications: list[ClarificationField] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=1, max_length=36)
    question: str = Field(default="Why did this perform better?", max_length=500)


class ExplainResponse(BaseModel):
    text: str
    mode: Literal["deterministic", "llm", "llm_fallback"]
    mode_detail: str = ""
    grounded_facts: dict[str, Any]


class AIStatus(BaseModel):
    llm_configured: bool
    provider: str
    model: str
    deterministic_always_available: bool = True


# --------------------------------------------------------------------------
# Agents
# --------------------------------------------------------------------------


class AgentProposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    baseline_run_id: str | None = Field(default=None, max_length=36)
    number_of_runs: int = Field(default=1000, ge=100, le=20_000)
    duration_days: int = Field(default=365, ge=30, le=730)


class AgentProposalOut(BaseModel):
    agent: str
    goal: str
    title: str
    rationale: str
    changes: list[dict[str, Any]]
    finance_verdict: Literal["approved", "vetoed"]
    finance_reason: str
    measured: dict[str, float] | None = None
    delta_vs_baseline: dict[str, float] | None = None
    rank: int | None = None


class AgentProposeResponse(BaseModel):
    baseline: dict[str, float]
    currency: str
    proposals: list[AgentProposalOut]
    runs_per_proposal: int
    note: str


# --------------------------------------------------------------------------
# Decisions (saved real-business decisions + predicted vs actual)
# --------------------------------------------------------------------------


class DecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    run_id: str | None = Field(default=None, max_length=36)
    scenario_id: str | None = Field(default=None, max_length=36)
    question: str = Field(min_length=1, max_length=4000)
    recommendation: str = Field(default="", max_length=8000)
    assumptions: list[Any] = Field(default_factory=list)


class DecisionOut(ORMModel):
    id: str
    business_id: str
    scenario_id: str | None
    run_id: str | None
    analysis_id: str | None = None
    question: str
    recommendation: str
    assumptions: list[Any] = Field(default_factory=list)
    created_at: datetime
    predicted: dict[str, float] | None = None
    actual: dict[str, float] | None = None
    error_pct: dict[str, float] | None = None


class ActualCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recorded_cost: float | None = None
    recorded_profit: float | None = None
    recorded_delivery_time: float | None = None
    recorded_late_rate: float | None = None
    note: str | None = None


class ActualOut(ORMModel):
    id: str
    decision_id: str
    run_id: str | None
    recorded_cost: float | None
    recorded_profit: float | None
    recorded_delivery_time: float | None
    recorded_late_rate: float | None
    note: str | None
    recorded_at: datetime


# --------------------------------------------------------------------------
# Decide flow (proactive decision analysis)
# --------------------------------------------------------------------------


class DecisionPrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    question: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=200)
    decision_kind: Literal[
        "network_change", "external_shock", "pricing", "other"
    ] = "network_change"
    changes: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[dict[str, Any]] | None = None


class DecisionPrepareResponse(BaseModel):
    business_id: str
    decision_kind: str
    assumptions: list[dict[str, Any]]
    assumption_classes: dict[str, int]
    economics: dict[str, dict[str, Any]]
    readiness: dict[str, Any]
    params_preview: dict[str, Any]
    change_text: list[str]


class DecisionAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_id: str = Field(min_length=1, max_length=36)
    question: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=200)
    decision_kind: Literal[
        "network_change", "external_shock", "pricing", "other"
    ] = "network_change"
    changes: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[dict[str, Any]] | None = None
    n_runs: int = Field(default=1500, ge=200, le=20000)
    alt_runs: int = Field(default=600, ge=100, le=5000)
    sweep_runs: int = Field(default=400, ge=50, le=3000)
    duration_days: int = Field(default=365, ge=30, le=730)
    seed: int = Field(default=12345, ge=0, le=2_147_483_647)


class AnalysisStatusOut(BaseModel):
    id: str
    status: str
    stage: str
    progress: float
    futures_done: int
    futures_total: int
    error: str | None = None


class AnalysisOut(BaseModel):
    id: str
    decision_id: str | None = None
    business_id: str
    question: str
    title: str
    decision_kind: str
    status: str
    stage: str
    progress: float
    currency: str
    verdict: dict[str, Any]
    comparison: dict[str, Any]
    baseline: dict[str, Any]
    proposed: dict[str, Any]
    outcome_range: dict[str, Any]
    alternatives: list[dict[str, Any]]
    sensitivity: list[dict[str, Any]]
    boundaries: list[dict[str, Any]]
    risk: dict[str, Any]
    assumptions: list[dict[str, Any]]
    readiness: dict[str, Any]
    error: str | None = None


Annotated_ = Annotated  # re-export guard for linters

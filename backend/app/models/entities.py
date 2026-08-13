"""ORM models for the WHAT IF? platform.

Schema notes:
  * Primary keys are string UUID4 for portability between SQLite and Postgres.
  * Money is stored in the business's own currency unit (see Business.currency).
  * `operating_cost` on a warehouse is a MONTHLY figure; the engine converts to
    a daily rate.  `operating_cost` on a vehicle is a PER-KILOMETRE figure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.models._helpers import new_uuid, utcnow


class Business(Base):
    __tablename__ = "business"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    # --- Economics -------------------------------------------------------
    # These drive every money figure the engine produces.  NULL means "not
    # supplied by this business", in which case the documented engine default
    # is used and the value is reported as an ASSUMPTION, never as fact.
    revenue_per_unit: Mapped[float | None] = mapped_column(Float, nullable=True)
    holding_cost_per_unit_day: Mapped[float | None] = mapped_column(Float, nullable=True)
    stockout_penalty_per_unit: Mapped[float | None] = mapped_column(Float, nullable=True)
    late_penalty_per_order: Mapped[float | None] = mapped_column(Float, nullable=True)
    units_per_order: Mapped[float | None] = mapped_column(Float, nullable=True)
    late_threshold_hours: Mapped[float | None] = mapped_column(Float, nullable=True)

    warehouses: Mapped[list["Warehouse"]] = relationship(
        back_populates="business", cascade="all, delete-orphan", lazy="selectin"
    )
    customers: Mapped[list["Customer"]] = relationship(
        back_populates="business", cascade="all, delete-orphan", lazy="selectin"
    )
    vehicles: Mapped[list["Vehicle"]] = relationship(
        back_populates="business", cascade="all, delete-orphan", lazy="selectin"
    )
    scenarios: Mapped[list["Scenario"]] = relationship(
        back_populates="business", cascade="all, delete-orphan"
    )


class Warehouse(Base):
    __tablename__ = "warehouse"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    capacity: Mapped[float] = mapped_column(Float, nullable=False)
    current_inventory: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    operating_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    business: Mapped[Business] = relationship(back_populates="warehouses")


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    daily_demand: Mapped[float] = mapped_column(Float, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    region: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    business: Mapped[Business] = relationship(back_populates="customers")


class Vehicle(Base):
    __tablename__ = "vehicle"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    capacity: Mapped[float] = mapped_column(Float, nullable=False)
    operating_cost: Mapped[float] = mapped_column(Float, nullable=False)  # per km
    speed: Mapped[float] = mapped_column(Float, nullable=False)  # effective km/h
    fixed_daily_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    home_warehouse_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("warehouse.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    business: Mapped[Business] = relationship(back_populates="vehicles")


class Scenario(Base):
    __tablename__ = "scenario"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    base_configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    is_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    business: Mapped[Business] = relationship(back_populates="scenarios")
    runs: Mapped[list["SimulationRun"]] = relationship(
        back_populates="scenario",
        cascade="all, delete-orphan",
        foreign_keys="SimulationRun.scenario_id",
    )


class SimulationRun(Base):
    __tablename__ = "simulation_run"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scenario_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scenario.id", ondelete="CASCADE"), nullable=False, index=True
    )
    baseline_scenario_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("scenario.id", ondelete="SET NULL"), nullable=True
    )
    number_of_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False, default=365)
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=12345)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    completed_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="standard")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    scenario: Mapped[Scenario] = relationship(
        back_populates="runs", foreign_keys=[scenario_id]
    )
    result: Mapped["SimulationResult | None"] = relationship(
        back_populates="run", cascade="all, delete-orphan", uselist=False
    )

    __table_args__ = (Index("ix_run_status_created", "status", "created_at"),)


class SimulationResult(Base):
    """Aggregate statistics for one simulation run set.

    All scalar columns are the MEAN across Monte Carlo runs.  Full
    distributional detail lives in the JSON columns.
    """

    __tablename__ = "simulation_result"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("simulation_run.id", ondelete="CASCADE"), nullable=False
    )

    total_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    revenue: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    profit: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    average_delivery_time: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    late_delivery_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    inventory_utilization: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    vehicle_utilization: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    service_level: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stockout_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    percentiles: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    distributions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    per_warehouse: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    drivers: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    risk: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    network_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    run: Mapped[SimulationRun] = relationship(back_populates="result")

    __table_args__ = (UniqueConstraint("run_id", name="uq_result_run"),)


class Decision(Base):
    """A saved, real-business decision: the retention unit of Foresight.

    Wraps a simulated analysis with the user's question, the computed verdict and
    the assumptions that were in force.  The `snapshot` column stores the whole
    decision artifact (assumptions, alternatives, boundaries, readiness, data
    provenance) at the moment of saving, so the report stays reproducible even
    after the underlying business data changes.  Actual outcomes are recorded
    later and compared back to the prediction (see ActualOutcome).
    """

    __tablename__ = "decision"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scenario_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("scenario.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )
    analysis_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recommendation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # decided | rejected | deferred | executed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="decided")
    assumptions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )


class Dataset(Base):
    """One committed data import, kept for provenance.

    Every decision records which dataset versions its business model was built
    from, so a prediction can always be traced back to the data that produced
    it.
    """

    __tablename__ = "dataset"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # warehouses|customers|vehicles
    filename: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    source_columns: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    mapping: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rows_in_file: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    replaced_existing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    issues: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )


class DecisionAnalysis(Base):
    """The full analysis behind one decision question.

    A single analysis owns several simulation legs: the current state, the
    proposed state, each alternative, and every point of every assumption sweep.
    All of them are real Monte Carlo runs; this row stores the aggregated,
    measured output plus the progress of the job that produced it.
    """

    __tablename__ = "decision_analysis"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scenario_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("scenario.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    decision_kind: Mapped[str] = mapped_column(String(40), nullable=False, default="network_change")
    changes: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    assumptions: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    economics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    dataset_versions: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    readiness: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    n_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=2000)
    alt_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=800)
    sweep_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=400)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False, default=365)
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=12345)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(60), nullable=False, default="queued")
    futures_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    futures_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    verdict: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    baseline: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    proposed: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    comparison: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    outcome_range: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    alternatives: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    sensitivity: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    boundaries: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    risk: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DecisionAlert(Base):
    """A decision Foresight detected in the business's own measured behaviour.

    An alert is only created when a simulated baseline actually exhibits the
    condition, the condition is material, and Foresight can simulate the options
    it offers.  `evidence` always carries the measured numbers behind it.
    """

    __tablename__ = "decision_alert"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    business_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="info")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    what_changed: Mapped[str] = mapped_column(Text, nullable=False, default="")
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decision_question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    options: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    __table_args__ = (
        UniqueConstraint("business_id", "kind", "status", name="uq_alert_open_per_kind"),
    )


class ActualOutcome(Base):
    """What actually happened after a decision was executed.

    Stored separately from the prediction so predicted-vs-actual error can be
    computed honestly.  Every field is optional: the user records what they
    can, and Foresight compares only what both sides have.
    """

    __tablename__ = "actual_outcome"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decision.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("simulation_run.id", ondelete="SET NULL"), nullable=True
    )
    recorded_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_delivery_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_late_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

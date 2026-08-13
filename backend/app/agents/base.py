"""Lightweight agent framework.

Agents propose changes. They never decide what happened -- every surviving
proposal is put through the simulation engine and ranked on measured results.

The interface is deliberately small so more agents (Warehouse, Supplier,
Customer, Logistics) can be added later without touching the orchestrator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.sim.types import NetworkSpec


@dataclass(frozen=True, slots=True)
class Observation:
    """What an agent is allowed to see before proposing."""

    spec: NetworkSpec
    metrics: dict[str, float]
    per_warehouse: list[dict[str, Any]]
    currency: str


@dataclass(slots=True)
class ProposedAction:
    agent: str
    title: str
    rationale: str
    changes: list[Any] = field(default_factory=list)
    expected_direction: str = ""
    estimated_annual_opex_delta: float = 0.0


@dataclass(slots=True)
class Verdict:
    approved: bool
    reason: str


class Agent(Protocol):
    name: str
    goal: str
    constraints: tuple[str, ...]
    available_actions: tuple[str, ...]

    def observe(self, observation: Observation) -> Observation: ...

    def propose(self, observation: Observation) -> list[ProposedAction]: ...

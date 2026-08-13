"""Monte Carlo orchestration.

Runs are executed in chunks.  Each chunk gets its own child SeedSequence
spawned from a single master seed, which gives independent streams that are
also perfectly reproducible.

Common random numbers: because the seed depends only on (master_seed, chunk
index), simulating two different scenarios with the same master seed makes run
*i* of each face identical stochastic conditions.  Paired comparison then
isolates the effect of the decision itself instead of drowning it in noise.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.sim.engine import ChunkOutcome, simulate_chunk
from app.sim.network import resolve_network
from app.sim.types import DEFAULT_PARAMS, NetworkSpec, ResolvedNetwork, SimParams

METRIC_FIELDS = (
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

DRIVER_FIELDS = (
    "driver_demand_level",
    "driver_fuel_index",
    "driver_traffic_index",
    "driver_disruption",
    "driver_lead_time",
)

EXTRA_FIELDS = (
    "cost_transport",
    "cost_vehicle_fixed",
    "cost_warehouse",
    "cost_holding",
    "cost_stockout_penalty",
    "cost_late_penalty",
    "demand_units",
    "delivered_units",
    "lost_units",
    "stockout_days",
    "first_stockout_day",
)


@dataclass(slots=True)
class MonteCarloResult:
    """Per-run arrays for every metric, concatenated across chunks."""

    n_runs: int
    duration_days: int
    metrics: dict[str, np.ndarray] = field(default_factory=dict)
    per_warehouse: dict[str, np.ndarray] = field(default_factory=dict)
    warehouse_names: tuple[str, ...] = ()

    def __getitem__(self, key: str) -> np.ndarray:
        return self.metrics[key]


def plan_chunks(n_runs: int, workers: int, chunk_size: int) -> list[int]:
    """Split runs into chunk sizes that keep every worker busy."""
    n_runs = max(int(n_runs), 1)
    workers = max(int(workers), 1)
    # Aim for ~2 chunks per worker so stragglers even out, but never make
    # chunks so small that per-chunk overhead dominates.
    target = max(64, min(chunk_size, -(-n_runs // (workers * 2))))
    chunks: list[int] = []
    remaining = n_runs
    while remaining > 0:
        take = min(target, remaining)
        chunks.append(take)
        remaining -= take
    return chunks


def chunk_seed(master_seed: int, chunk_index: int) -> np.random.SeedSequence:
    """Deterministic, independent stream for one chunk."""
    return np.random.SeedSequence([int(master_seed), int(chunk_index)])


def run_one_chunk(
    resolved: ResolvedNetwork,
    n_runs: int,
    duration_days: int,
    master_seed: int,
    chunk_index: int,
    fuel_multiplier: float,
    params: SimParams,
) -> ChunkOutcome:
    """Top-level function so it can be pickled to a worker process."""
    return simulate_chunk(
        resolved,
        n_runs=n_runs,
        duration_days=duration_days,
        seed_seq=chunk_seed(master_seed, chunk_index),
        spec_fuel_multiplier=fuel_multiplier,
        params=params,
    )


def _merge(outcomes: list[ChunkOutcome], duration_days: int) -> MonteCarloResult:
    if not outcomes:
        raise ValueError("No simulation output to merge.")

    metrics: dict[str, np.ndarray] = {}
    for name in METRIC_FIELDS + DRIVER_FIELDS + EXTRA_FIELDS:
        metrics[name] = np.concatenate([getattr(o, name) for o in outcomes])

    per_wh: dict[str, np.ndarray] = {}
    for name in (
        "per_warehouse_delivered",
        "per_warehouse_lost",
        "per_warehouse_cost",
        "per_warehouse_inventory",
        "per_warehouse_trips",
    ):
        per_wh[name] = np.concatenate([getattr(o, name) for o in outcomes], axis=0)

    return MonteCarloResult(
        n_runs=int(metrics["total_cost"].size),
        duration_days=duration_days,
        metrics=metrics,
        per_warehouse=per_wh,
        warehouse_names=outcomes[0].warehouse_names,
    )


def run_monte_carlo(
    spec: NetworkSpec,
    n_runs: int,
    duration_days: int = 365,
    seed: int = 12345,
    params: SimParams = DEFAULT_PARAMS,
    workers: int = 1,
    chunk_size: int = 1024,
    executor: Any | None = None,
    progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> MonteCarloResult:
    """Run `n_runs` futures, optionally across a process pool.

    `progress` is called with the cumulative completed run count after each
    chunk.  `should_cancel` is polled between chunks so a user can stop a long
    job without killing the server.
    """
    resolved = resolve_network(spec, params)
    sizes = plan_chunks(n_runs, workers, chunk_size)
    outcomes: list[ChunkOutcome] = []
    done = 0

    if executor is None:
        for i, size in enumerate(sizes):
            if should_cancel is not None and should_cancel():
                break
            outcomes.append(
                run_one_chunk(
                    resolved, size, duration_days, seed, i, spec.fuel_multiplier, params
                )
            )
            done += size
            if progress is not None:
                progress(done)
    else:
        futures = {
            executor.submit(
                run_one_chunk,
                resolved,
                size,
                duration_days,
                seed,
                i,
                spec.fuel_multiplier,
                params,
            ): (i, size)
            for i, size in enumerate(sizes)
        }
        from concurrent.futures import as_completed

        cancelled = False
        for fut in as_completed(futures):
            _, size = futures[fut]
            if cancelled:
                continue
            if should_cancel is not None and should_cancel():
                cancelled = True
                for other in futures:
                    other.cancel()
                continue
            outcomes.append(fut.result())
            done += size
            if progress is not None:
                progress(done)

    if not outcomes:
        raise RuntimeError("Simulation produced no results (cancelled before first chunk).")

    return _merge(outcomes, duration_days)

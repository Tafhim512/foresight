"""Core simulation types and the economic/behavioural assumptions of the model.

Everything in `SimParams` is a MODEL ASSUMPTION, not a measured fact.  They are
collected in one place so they can be audited, documented in the README and
later calibrated against real data.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

# ---------------------------------------------------------------------------
# Network description
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WarehouseSpec:
    name: str
    latitude: float
    longitude: float
    capacity: float
    operating_cost: float  # per month
    initial_inventory: float


@dataclass(frozen=True, slots=True)
class CustomerSpec:
    name: str
    latitude: float
    longitude: float
    daily_demand: float
    priority: int = 2


@dataclass(frozen=True, slots=True)
class VehicleSpec:
    name: str
    capacity: float
    operating_cost: float  # per km
    speed: float  # effective km/h
    fixed_daily_cost: float


@dataclass(frozen=True, slots=True)
class NetworkSpec:
    """A fully-resolved network: the baseline with all scenario changes applied."""

    warehouses: tuple[WarehouseSpec, ...]
    customers: tuple[CustomerSpec, ...]
    vehicles: tuple[VehicleSpec, ...]
    demand_multiplier: float = 1.0
    fuel_multiplier: float = 1.0
    delivery_cost_multiplier: float = 1.0

    def with_overrides(self, **kwargs: Any) -> "NetworkSpec":
        return replace(self, **kwargs)


# ---------------------------------------------------------------------------
# Model assumptions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SimParams:
    # --- Commercial ---
    # Gross contribution earned per unit delivered (not the retail price).
    revenue_per_unit: float = 27.0
    # Carrying cost per unit per day: roughly 25%/year on a ~200 BDT unit.
    holding_cost_per_unit_day: float = 0.14
    stockout_penalty_per_unit: float = 45.0
    late_penalty_per_order: float = 60.0
    units_per_order: float = 10.0

    # --- Service definition ---
    late_threshold_hours: float = 24.0
    service_time_hours: float = 1.2
    work_hours_per_day: float = 10.0
    # Order cut-off, picking and next-morning dispatch, before a vehicle moves.
    dispatch_wait_hours: float = 12.0
    # Spread of individual delivery times around a distance band's mean
    # (lognormal sigma).  Drives the late-delivery probability.
    delivery_time_sigma: float = 0.18

    # --- Demand stochasticity ---
    demand_cv: float = 0.35  # per-customer daily coefficient of variation
    demand_level_sd: float = 0.12  # run-level demand regime
    demand_level_min: float = 0.5
    demand_level_max: float = 1.6
    seasonality_amplitude: float = 0.12
    weekday_factors: tuple[float, ...] = (1.06, 1.06, 1.02, 1.0, 1.04, 0.92, 0.78)

    # --- Cost stochasticity ---
    fuel_sd: float = 0.15
    fuel_min: float = 0.6
    fuel_max: float = 1.8
    traffic_sd: float = 0.10
    traffic_daily_sigma: float = 0.08

    # --- Supply ---
    lead_time_mean: float = 4.0
    lead_time_sd: float = 1.5
    lead_bias_sd: float = 0.6  # persistent per-run supplier reliability offset
    lead_time_min: int = 1
    lead_time_max: int = 14
    safety_days: float = 3.0
    target_fill_ratio: float = 0.90  # order-up-to level as a share of capacity
    # Days of demand a site's capacity is expected to cover.  Kept equal to
    # lead time + safety stock so the assignment step and the (s,S) reorder
    # policy agree about how much throughput a given capacity can sustain.
    cover_days: float = 7.0

    # --- Disruption ---
    disruption_prob: float = 0.12
    disruption_min_days: int = 5
    disruption_max_days: int = 15

    # --- Fleet ---
    breakdown_prob: float = 0.03
    max_trips_cap: int = 6

    # --- Numerics ---
    distance_bins: int = 12

    def as_dict(self) -> dict[str, Any]:
        return {
            f.name: getattr(self, f.name)
            for f in self.__dataclass_fields__.values()  # type: ignore[attr-defined]
        }


DEFAULT_PARAMS = SimParams()


def deterministic_params(base: SimParams = DEFAULT_PARAMS) -> SimParams:
    """A copy of `base` with every stochastic driver switched off.

    Two runs under these parameters are bit-identical, which makes the model
    auditable and lets the vectorised engine be checked against the scalar
    reference implementation.
    """
    return replace(
        base,
        demand_cv=0.0,
        demand_level_sd=0.0,
        fuel_sd=0.0,
        traffic_sd=0.0,
        traffic_daily_sigma=0.0,
        lead_time_sd=0.0,
        lead_bias_sd=0.0,
        disruption_prob=0.0,
        breakdown_prob=0.0,
    )


# ---------------------------------------------------------------------------
# Resolved network (assignment + binning), ready for the vectorised engine
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResolvedNetwork:
    """Deterministic pre-computation shared by every Monte Carlo run."""

    warehouse_names: tuple[str, ...]
    wh_capacity: Any  # np.ndarray (W,)
    wh_operating_cost_daily: Any  # np.ndarray (W,)
    wh_initial_inventory: Any  # np.ndarray (W,)
    wh_fleet_count: Any  # np.ndarray (W,) int
    wh_vehicle_capacity: Any  # np.ndarray (W,) mean capacity of allocated fleet
    wh_cost_per_km: Any  # np.ndarray (W,)
    wh_speed: Any  # np.ndarray (W,)
    wh_mean_demand: Any  # np.ndarray (W,)
    wh_mean_distance: Any  # np.ndarray (W,)

    bin_wh_index: Any  # np.ndarray (B,) int
    bin_offsets: Any  # np.ndarray (W,) int  -> reduceat start indices
    bin_mean_demand: Any  # np.ndarray (B,)
    bin_distance: Any  # np.ndarray (B,)
    bin_count: Any  # np.ndarray (B,) int
    bin_sigma: Any  # np.ndarray (B,) lognormal sigma for daily noise

    fleet_fixed_daily_cost: float
    total_vehicles: int
    total_mean_demand: float
    assignment: tuple[int, ...]  # customer index -> warehouse index
    customer_distance: Any  # np.ndarray (C,) distance to assigned warehouse
    unserved_customers: tuple[int, ...]

    def is_empty(self) -> bool:
        return len(self.warehouse_names) == 0

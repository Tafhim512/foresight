"""The simulation engine.

A discrete-daily, stochastic logistics model, vectorised across Monte Carlo
runs.  One call simulates a whole chunk of runs simultaneously: every array is
shaped (R, ...) where R is the number of runs in the chunk.

Model outline, per simulated day
--------------------------------
 1. Sample customer demand      (run regime x seasonality x weekday x noise)
 2. Receive supplier deliveries (lead-time pipeline, blocked during disruption)
 3. Ship what stock allows      (shortfall = lost sale + penalty)
 4. Dispatch what the fleet allows (shortfall = backlog, delivered late)
 5. Derive delivery times from real distance, speed, traffic and queueing
 6. Accrue costs from the events that actually happened

Nothing here is hardcoded toward a particular answer: change the inputs and the
outputs move accordingly.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.sim.types import DEFAULT_PARAMS, NetworkSpec, ResolvedNetwork, SimParams
from app.sim.network import resolve_network

EPS = 1e-9


def _norm_cdf(x: np.ndarray) -> np.ndarray:
    """Standard normal CDF (tanh approximation, abs error < 1e-3).

    Used to turn a distance band's mean delivery time into the share of
    individual orders that breach the lateness threshold, without pulling in
    SciPy for a single function.
    """
    return 0.5 * (1.0 + np.tanh(0.7978845608 * (x + 0.044715 * x * x * x)))


@dataclass(slots=True)
class ChunkOutcome:
    """Per-run results for one chunk. Every array has shape (R,)."""

    total_cost: np.ndarray
    revenue: np.ndarray
    profit: np.ndarray
    average_delivery_time: np.ndarray
    late_delivery_rate: np.ndarray
    inventory_utilization: np.ndarray
    vehicle_utilization: np.ndarray
    service_level: np.ndarray
    stockout_rate: np.ndarray
    stockout_days: np.ndarray
    first_stockout_day: np.ndarray

    cost_transport: np.ndarray
    cost_vehicle_fixed: np.ndarray
    cost_warehouse: np.ndarray
    cost_holding: np.ndarray
    cost_stockout_penalty: np.ndarray
    cost_late_penalty: np.ndarray

    demand_units: np.ndarray
    delivered_units: np.ndarray
    lost_units: np.ndarray

    driver_demand_level: np.ndarray
    driver_fuel_index: np.ndarray
    driver_traffic_index: np.ndarray
    driver_disruption: np.ndarray
    driver_lead_time: np.ndarray

    per_warehouse_delivered: np.ndarray  # (R, W)
    per_warehouse_lost: np.ndarray  # (R, W)
    per_warehouse_cost: np.ndarray  # (R, W)
    per_warehouse_inventory: np.ndarray  # (R, W)
    per_warehouse_trips: np.ndarray  # (R, W)

    warehouse_names: tuple[str, ...] = field(default_factory=tuple)


def simulate_chunk(
    resolved: ResolvedNetwork,
    n_runs: int,
    duration_days: int,
    seed_seq: np.random.SeedSequence,
    spec_fuel_multiplier: float = 1.0,
    params: SimParams = DEFAULT_PARAMS,
) -> ChunkOutcome:
    """Simulate `n_runs` independent futures of `duration_days` each."""
    rng = np.random.default_rng(seed_seq)
    R = int(n_runs)
    W = len(resolved.warehouse_names)
    B = int(resolved.bin_mean_demand.size)
    D = int(duration_days)

    if W == 0 or B == 0:
        raise ValueError("Cannot simulate a network with no warehouses.")

    capacity = resolved.wh_capacity
    veh_cap = np.maximum(resolved.wh_vehicle_capacity, 1.0)
    speed = np.maximum(resolved.wh_speed, 1.0)
    cost_per_km = resolved.wh_cost_per_km
    fleet = resolved.wh_fleet_count.astype(np.int64)
    offsets = resolved.bin_offsets
    bin_wh = resolved.bin_wh_index
    bin_dist = resolved.bin_distance
    bin_dem_mean = resolved.bin_mean_demand
    bin_sigma = resolved.bin_sigma
    wh_mean_demand = np.maximum(resolved.wh_mean_demand, EPS)

    # A vehicle's working day is consumed by round trips.  Short-haul bands
    # allow several trips per day, long-haul bands only one -- so distance
    # translates directly into how much fleet a band consumes.
    bin_round_trip_h = 2.0 * bin_dist / speed[bin_wh] + params.service_time_hours
    bin_round_trip_h = np.maximum(bin_round_trip_h, 0.25)
    bin_max_trips = np.clip(
        np.floor(params.work_hours_per_day / bin_round_trip_h), 1, params.max_trips_cap
    )

    # ---- Run-level stochastic drivers ------------------------------------
    demand_level = np.clip(
        rng.normal(1.0, params.demand_level_sd, size=R),
        params.demand_level_min,
        params.demand_level_max,
    )
    fuel_index = (
        np.clip(rng.normal(1.0, params.fuel_sd, size=R), params.fuel_min, params.fuel_max)
        * spec_fuel_multiplier
    )
    traffic_index = np.clip(rng.normal(1.0, params.traffic_sd, size=R), 0.7, 1.6)
    has_disruption = rng.random(R) < params.disruption_prob
    disruption_len = rng.integers(
        params.disruption_min_days, params.disruption_max_days + 1, size=R
    )
    disruption_start = rng.integers(0, max(D - 1, 1), size=R)
    run_lead_bias = rng.normal(0.0, params.lead_bias_sd, size=R)

    # ---- State ------------------------------------------------------------
    L = params.lead_time_max + 2
    inv = np.tile(np.minimum(resolved.wh_initial_inventory, capacity), (R, 1)).astype(np.float64)
    pipeline = np.zeros((R, W, L), dtype=np.float64)
    backlog = np.zeros((R, W), dtype=np.float64)

    rows = np.repeat(np.arange(R), W)
    cols = np.tile(np.arange(W), R)

    # ---- Accumulators -----------------------------------------------------
    acc_transport = np.zeros(R)
    acc_holding = np.zeros(R)
    acc_stockout_pen = np.zeros(R)
    acc_late_pen = np.zeros(R)
    acc_demand = np.zeros(R)
    acc_delivered = np.zeros(R)
    acc_lost = np.zeros(R)
    acc_late_units = np.zeros(R)
    acc_dt_weighted = np.zeros(R)
    acc_inv_util = np.zeros(R)
    acc_trips_done = np.zeros(R)
    acc_trips_avail = np.zeros(R)
    stockout_days = np.zeros(R)
    first_stockout = np.full(R, -1.0)
    acc_lead = np.zeros(R)

    pw_delivered = np.zeros((R, W))
    pw_lost = np.zeros((R, W))
    pw_cost = np.zeros((R, W))
    pw_inventory = np.zeros((R, W))
    pw_trips = np.zeros((R, W))

    days = np.arange(D)
    seasonality = 1.0 + params.seasonality_amplitude * np.sin(2.0 * np.pi * (days - 60) / 365.0)
    wf = np.asarray(params.weekday_factors, dtype=np.float64)
    wf = wf / wf.mean()
    weekday = wf[days % 7]

    lognorm_mu = -0.5 * bin_sigma**2
    reorder_point = wh_mean_demand * (params.lead_time_mean + params.safety_days)
    order_up_to = capacity * params.target_fill_ratio

    inv_cap_safe = np.maximum(capacity, EPS)

    for day in range(D):
        # --- 1. Demand ----------------------------------------------------
        noise = np.exp(rng.standard_normal((R, B)) * bin_sigma[None, :] + lognorm_mu[None, :])
        bin_demand = (
            bin_dem_mean[None, :]
            * demand_level[:, None]
            * (seasonality[day] * weekday[day])
            * noise
        )
        demand_w = np.add.reduceat(bin_demand, offsets, axis=1)
        demand_w_safe = np.maximum(demand_w, EPS)

        # --- 2. Supplier arrivals ------------------------------------------
        slot = day % L
        arrivals = pipeline[:, :, slot].copy()
        pipeline[:, :, slot] = 0.0

        disrupted = (
            has_disruption
            & (day >= disruption_start)
            & (day < disruption_start + disruption_len)
        )
        if disrupted.any():
            blocked = disrupted[:, None]
            deferred = np.where(blocked, arrivals, 0.0)
            arrivals = np.where(blocked, 0.0, arrivals)
            pipeline[:, :, (day + 1) % L] += deferred

        # --- 3. Stock-limited fulfilment ------------------------------------
        available = inv + arrivals
        backlog_in = backlog
        need_w = demand_w + backlog_in
        stock_limited = np.minimum(available, need_w)
        lost_w = need_w - stock_limited

        # --- 4. Fleet-limited dispatch --------------------------------------
        # Routes consolidate many customer orders, so trips are volume-driven
        # rather than one-per-stop.  Each band's work is then converted into
        # vehicle-days using how many round trips that band allows per day.
        ship_ratio = stock_limited / demand_w_safe
        bin_ship = bin_demand * ship_ratio[:, bin_wh]

        trips_bin = bin_ship / veh_cap[bin_wh][None, :]
        vdays_bin = trips_bin / bin_max_trips[None, :]
        vdays_needed_w = np.add.reduceat(vdays_bin, offsets, axis=1)

        working = rng.binomial(fleet[None, :], 1.0 - params.breakdown_prob, size=(R, W))
        vdays_avail_w = working.astype(np.float64)

        serve_ratio = np.where(
            vdays_needed_w > 0,
            np.minimum(1.0, vdays_avail_w / np.maximum(vdays_needed_w, EPS)),
            1.0,
        )
        delivered_w = stock_limited * serve_ratio
        backlog = stock_limited - delivered_w

        # --- 5. Delivery time & lateness ------------------------------------
        daily_traffic = traffic_index * np.exp(
            rng.standard_normal(R) * params.traffic_daily_sigma - 0.5 * params.traffic_daily_sigma**2
        )
        travel_h = (2.0 * bin_dist[None, :] / speed[bin_wh][None, :]) * daily_traffic[:, None]
        # When demanded vehicle-days exceed the fleet, everything queues.
        overload_w = np.maximum(0.0, vdays_needed_w - vdays_avail_w) / np.maximum(
            vdays_avail_w, 1.0
        )
        congestion_w = overload_w * params.work_hours_per_day
        dt_bin = (
            travel_h
            + params.service_time_hours
            + params.dispatch_wait_hours
            + congestion_w[:, bin_wh]
        )
        dt_bin = np.maximum(dt_bin, 0.1)

        z = (np.log(params.late_threshold_hours) - np.log(dt_bin)) / params.delivery_time_sigma
        late_frac_bin = 1.0 - _norm_cdf(z)

        delivered_bin = bin_ship * serve_ratio[:, bin_wh]
        delivered_total = delivered_w.sum(axis=1)
        backlog_added = backlog.sum(axis=1)

        acc_dt_weighted += (delivered_bin * dt_bin).sum(axis=1)

        # Lateness, counted exactly once per unit.  Deliveries clear yesterday's
        # backlog first (FIFO); those units are late by construction.  Units
        # shipped the same day are late only if their delivery time breached the
        # threshold.  Units backlogged today are counted when they are cleared,
        # not now, so nothing is double counted.
        delivered_w_safe = np.maximum(delivered_w, EPS)
        late_frac_w = (
            np.add.reduceat(delivered_bin * late_frac_bin, offsets, axis=1) / delivered_w_safe
        )
        backlog_cleared = np.minimum(delivered_w, backlog_in)
        fresh_delivered = delivered_w - backlog_cleared
        late_today = (backlog_cleared + fresh_delivered * late_frac_w).sum(axis=1)
        acc_late_units += late_today

        # --- 6. Costs from realised events -----------------------------------
        trips_done_bin = trips_bin * serve_ratio[:, bin_wh]
        transport_bin = (
            trips_done_bin * 2.0 * bin_dist[None, :] * cost_per_km[bin_wh][None, :]
        )
        transport = transport_bin.sum(axis=1) * fuel_index

        # --- 7. Inventory update & replenishment -----------------------------
        inv = available - delivered_w
        holding = inv.sum(axis=1) * params.holding_cost_per_unit_day

        on_order = pipeline.sum(axis=2)
        position = inv + on_order
        order_qty = np.where(
            position < reorder_point[None, :],
            np.maximum(order_up_to[None, :] - position, 0.0),
            0.0,
        )
        lead = np.clip(
            np.rint(
                rng.normal(params.lead_time_mean, params.lead_time_sd, size=(R, W))
                + run_lead_bias[:, None]
            ),
            params.lead_time_min,
            params.lead_time_max,
        ).astype(np.int64)
        arrival_slot = (day + lead) % L
        # (row, col) pairs are unique, so this scatter-add is collision-free.
        pipeline[rows, cols, arrival_slot.ravel()] += order_qty.ravel()
        acc_lead += lead.mean(axis=1)

        # --- 8. Accumulate ----------------------------------------------------
        lost_total = lost_w.sum(axis=1)

        acc_transport += transport
        acc_holding += holding
        acc_stockout_pen += lost_total * params.stockout_penalty_per_unit
        acc_late_pen += (late_today / params.units_per_order) * params.late_penalty_per_order
        acc_demand += demand_w.sum(axis=1)
        acc_delivered += delivered_total
        acc_lost += lost_total
        acc_inv_util += (inv / inv_cap_safe[None, :]).mean(axis=1)
        acc_trips_done += np.minimum(vdays_needed_w, vdays_avail_w).sum(axis=1)
        acc_trips_avail += vdays_avail_w.sum(axis=1)

        had_stockout = lost_total > 1.0
        stockout_days += had_stockout
        newly = had_stockout & (first_stockout < 0)
        first_stockout = np.where(newly, float(day), first_stockout)

        pw_delivered += delivered_w
        pw_lost += lost_w
        pw_inventory += inv
        pw_trips += np.minimum(vdays_needed_w, vdays_avail_w)
        pw_cost += (
            np.add.reduceat(transport_bin, offsets, axis=1) * fuel_index[:, None]
        )

    # ---- Fixed costs over the horizon --------------------------------------
    cost_vehicle_fixed = np.full(R, resolved.fleet_fixed_daily_cost * D)
    cost_warehouse = np.full(R, float(resolved.wh_operating_cost_daily.sum()) * D)

    total_cost = (
        acc_transport
        + cost_vehicle_fixed
        + cost_warehouse
        + acc_holding
        + acc_stockout_pen
        + acc_late_pen
    )
    revenue = acc_delivered * params.revenue_per_unit
    profit = revenue - total_cost

    delivered_safe = np.maximum(acc_delivered, EPS)
    demand_safe = np.maximum(acc_demand, EPS)

    avg_dt = acc_dt_weighted / delivered_safe
    late_rate = np.clip(acc_late_units / delivered_safe, 0.0, 1.0)
    inv_util = acc_inv_util / D
    veh_util = acc_trips_done / np.maximum(acc_trips_avail, EPS)
    service_level = np.clip(acc_delivered / demand_safe, 0.0, 1.0)
    stockout_rate = np.clip(acc_lost / demand_safe, 0.0, 1.0)

    # Annualise so runs of different horizons stay comparable.
    ann = 365.0 / float(D)

    return ChunkOutcome(
        total_cost=total_cost * ann,
        revenue=revenue * ann,
        profit=profit * ann,
        average_delivery_time=avg_dt,
        late_delivery_rate=late_rate,
        inventory_utilization=inv_util,
        vehicle_utilization=veh_util,
        service_level=service_level,
        stockout_rate=stockout_rate,
        stockout_days=stockout_days,
        first_stockout_day=first_stockout,
        cost_transport=acc_transport * ann,
        cost_vehicle_fixed=cost_vehicle_fixed * ann,
        cost_warehouse=cost_warehouse * ann,
        cost_holding=acc_holding * ann,
        cost_stockout_penalty=acc_stockout_pen * ann,
        cost_late_penalty=acc_late_pen * ann,
        demand_units=acc_demand * ann,
        delivered_units=acc_delivered * ann,
        lost_units=acc_lost * ann,
        driver_demand_level=demand_level,
        driver_fuel_index=fuel_index,
        driver_traffic_index=traffic_index,
        driver_disruption=has_disruption.astype(np.float64),
        driver_lead_time=acc_lead / D,
        per_warehouse_delivered=pw_delivered * ann,
        per_warehouse_lost=pw_lost * ann,
        per_warehouse_cost=pw_cost * ann,
        per_warehouse_inventory=pw_inventory / D,
        per_warehouse_trips=pw_trips * ann,
        warehouse_names=resolved.warehouse_names,
    )


def simulate(
    spec: NetworkSpec,
    n_runs: int = 1,
    duration_days: int = 365,
    seed: int = 12345,
    params: SimParams = DEFAULT_PARAMS,
    exact_bins: bool = False,
) -> ChunkOutcome:
    """Convenience wrapper: resolve a spec then simulate it in one chunk."""
    resolved = resolve_network(spec, params, exact_bins=exact_bins)
    return simulate_chunk(
        resolved,
        n_runs=n_runs,
        duration_days=duration_days,
        seed_seq=np.random.SeedSequence(seed),
        spec_fuel_multiplier=spec.fuel_multiplier,
        params=params,
    )

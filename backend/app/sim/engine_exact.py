"""Independent scalar reference implementation of the simulation model.

This is deliberately written in plain Python loops, per customer, with no
vectorisation and no distance binning.  It exists purely so the tests can check
the fast engine against a second, simpler implementation of the same rules.

It is far too slow for production use and is never called by the API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.sim.distance import road_distance_km
from app.sim.network import assign_customers, allocate_fleet, estimate_workload
from app.sim.types import DEFAULT_PARAMS, NetworkSpec, SimParams


@dataclass(slots=True)
class ExactOutcome:
    total_cost: float
    revenue: float
    profit: float
    average_delivery_time: float
    late_delivery_rate: float
    service_level: float
    vehicle_utilization: float
    inventory_utilization: float
    delivered_units: float
    lost_units: float
    cost_transport: float
    cost_warehouse: float
    cost_vehicle_fixed: float
    cost_holding: float


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.tanh(0.7978845608 * (x + 0.044715 * x**3)))


def simulate_exact_deterministic(
    spec: NetworkSpec,
    duration_days: int = 365,
    params: SimParams = DEFAULT_PARAMS,
) -> ExactOutcome:
    """Run one fully deterministic future, customer by customer.

    All stochastic drivers are pinned to their expected values, so this is a
    pure structural reference for the same equations the fast engine uses.
    """
    n_w = len(spec.warehouses)
    n_c = len(spec.customers)
    if n_w == 0 or n_c == 0:
        raise ValueError("Need at least one warehouse and one customer.")

    assignment, _dist, _unserved = assign_customers(spec, params)

    # Per-customer road distance to its assigned warehouse.
    cust_dist: list[float] = []
    cust_dem: list[float] = []
    for ci, cust in enumerate(spec.customers):
        wh = spec.warehouses[assignment[ci]]
        cust_dist.append(
            float(road_distance_km(wh.latitude, wh.longitude, cust.latitude, cust.longitude))
        )
        cust_dem.append(cust.daily_demand * spec.demand_multiplier)

    wh_demand = [0.0] * n_w
    for ci in range(n_c):
        wh_demand[assignment[ci]] += cust_dem[ci]

    import numpy as np

    workload = estimate_workload(
        spec, np.array(assignment), np.array(cust_dist), params
    )
    fleet = allocate_fleet(spec, workload).tolist()

    # Fleet characteristics, mirroring resolve_network's allocation rule.
    if spec.vehicles:
        caps = [v.capacity for v in spec.vehicles]
        cpks = [v.operating_cost for v in spec.vehicles]
        spds = [v.speed for v in spec.vehicles]
        veh_order = sorted(range(len(caps)), key=lambda i: (-caps[i], i))
        wh_by_demand = sorted(range(n_w), key=lambda i: (-wh_demand[i], i))
        buckets: list[list[int]] = [[] for _ in range(n_w)]
        remaining = list(fleet)
        cursor = 0
        while cursor < len(veh_order):
            placed = False
            for wi in wh_by_demand:
                if remaining[wi] > 0 and cursor < len(veh_order):
                    buckets[wi].append(veh_order[cursor])
                    remaining[wi] -= 1
                    cursor += 1
                    placed = True
            if not placed:
                break
        wh_vcap = [
            (sum(caps[i] for i in b) / len(b)) if b else (sum(caps) / len(caps))
            for b in buckets
        ]
        wh_cpk = [
            (sum(cpks[i] for i in b) / len(b)) if b else (sum(cpks) / len(cpks))
            for b in buckets
        ]
        wh_spd = [
            (sum(spds[i] for i in b) / len(b)) if b else (sum(spds) / len(spds))
            for b in buckets
        ]
        fleet_fixed = sum(v.fixed_daily_cost for v in spec.vehicles)
    else:
        wh_vcap = [700.0] * n_w
        wh_cpk = [24.0] * n_w
        wh_spd = [38.0] * n_w
        fleet_fixed = 0.0

    wh_cpk = [c * spec.delivery_cost_multiplier for c in wh_cpk]

    # Demand-weighted mean distance per warehouse (drives round-trip time).
    wh_mean_dist = [0.0] * n_w
    for wi in range(n_w):
        num = sum(cust_dist[ci] * cust_dem[ci] for ci in range(n_c) if assignment[ci] == wi)
        den = sum(cust_dem[ci] for ci in range(n_c) if assignment[ci] == wi)
        wh_mean_dist[wi] = num / den if den > 0 else 0.0

    # Per-customer round-trip time and the trips-per-day it permits.
    cust_round_trip = [
        max(
            2.0 * cust_dist[ci] / max(wh_spd[assignment[ci]], 1.0) + params.service_time_hours,
            0.25,
        )
        for ci in range(n_c)
    ]
    cust_max_trips = [
        min(max(math.floor(params.work_hours_per_day / cust_round_trip[ci]), 1), params.max_trips_cap)
        for ci in range(n_c)
    ]

    inv = [min(w.initial_inventory, w.capacity) for w in spec.warehouses]
    backlog = [0.0] * n_w
    lead = int(round(params.lead_time_mean))
    L = params.lead_time_max + 2
    pipeline = [[0.0] * L for _ in range(n_w)]

    wf = list(params.weekday_factors)
    wf_mean = sum(wf) / len(wf)
    wf = [f / wf_mean for f in wf]

    tot_transport = 0.0
    tot_holding = 0.0
    tot_stockout_pen = 0.0
    tot_late_pen = 0.0
    tot_demand = 0.0
    tot_delivered = 0.0
    tot_lost = 0.0
    tot_late = 0.0
    tot_dt_weighted = 0.0
    tot_inv_util = 0.0
    trips_done_all = 0.0
    trips_avail_all = 0.0

    reorder_point = [wh_demand[wi] * (params.lead_time_mean + params.safety_days) for wi in range(n_w)]
    order_up_to = [w.capacity * params.target_fill_ratio for w in spec.warehouses]

    for day in range(duration_days):
        season = 1.0 + params.seasonality_amplitude * math.sin(2.0 * math.pi * (day - 60) / 365.0)
        wday = wf[day % 7]
        factor = season * wday

        cust_demand_today = [cust_dem[ci] * factor for ci in range(n_c)]
        demand_w = [0.0] * n_w
        for ci in range(n_c):
            demand_w[assignment[ci]] += cust_demand_today[ci]

        slot = day % L
        for wi in range(n_w):
            arrival = pipeline[wi][slot]
            pipeline[wi][slot] = 0.0
            available = inv[wi] + arrival
            backlog_in = backlog[wi]
            need = demand_w[wi] + backlog_in
            stock_limited = min(available, need)
            lost = need - stock_limited
            ship_ratio = stock_limited / demand_w[wi] if demand_w[wi] > 0 else 0.0

            trips_needed = 0.0
            vdays_needed = 0.0
            for ci in range(n_c):
                if assignment[ci] != wi:
                    continue
                t = cust_demand_today[ci] * ship_ratio / wh_vcap[wi]
                trips_needed += t
                vdays_needed += t / cust_max_trips[ci]

            vdays_avail = float(fleet[wi])
            serve_ratio = (
                min(1.0, vdays_avail / vdays_needed) if vdays_needed > 0 else 1.0
            )

            delivered = stock_limited * serve_ratio
            backlog[wi] = stock_limited - delivered
            inv[wi] = available - delivered

            congestion = (
                max(0.0, vdays_needed - vdays_avail)
                / max(vdays_avail, 1.0)
                * params.work_hours_per_day
            )

            late_units_bin = 0.0
            for ci in range(n_c):
                if assignment[ci] != wi:
                    continue
                units = cust_demand_today[ci] * ship_ratio * serve_ratio
                if units <= 0:
                    continue
                dt = (
                    2.0 * cust_dist[ci] / max(wh_spd[wi], 1.0)
                    + params.service_time_hours
                    + params.dispatch_wait_hours
                    + congestion
                )
                dt = max(dt, 0.1)
                z = (
                    math.log(params.late_threshold_hours) - math.log(dt)
                ) / params.delivery_time_sigma
                late_units_bin += units * (1.0 - _norm_cdf(z))
                tot_dt_weighted += units * dt
                trips_for_cust = cust_demand_today[ci] * ship_ratio * serve_ratio / wh_vcap[wi]
                tot_transport += trips_for_cust * 2.0 * cust_dist[ci] * wh_cpk[wi]

            # Same FIFO lateness accounting as the vectorised engine.
            late_frac = late_units_bin / delivered if delivered > 0 else 0.0
            backlog_cleared = min(delivered, backlog_in)
            fresh = delivered - backlog_cleared
            tot_late += backlog_cleared + fresh * late_frac

            tot_delivered += delivered
            tot_lost += lost
            tot_demand += demand_w[wi]
            trips_done_all += min(vdays_needed, vdays_avail)
            trips_avail_all += vdays_avail
            tot_stockout_pen += lost * params.stockout_penalty_per_unit

            on_order = sum(pipeline[wi])
            position = inv[wi] + on_order
            if position < reorder_point[wi]:
                qty = max(order_up_to[wi] - position, 0.0)
                pipeline[wi][(day + lead) % L] += qty

        tot_holding += sum(inv) * params.holding_cost_per_unit_day
        tot_inv_util += sum(
            inv[wi] / max(spec.warehouses[wi].capacity, 1e-9) for wi in range(n_w)
        ) / n_w

    late_units_total = tot_late
    tot_late_pen = late_units_total / params.units_per_order * params.late_penalty_per_order

    cost_wh = sum(w.operating_cost / 30.44 for w in spec.warehouses) * duration_days
    cost_veh_fixed = fleet_fixed * duration_days
    total_cost = tot_transport + cost_wh + cost_veh_fixed + tot_holding + tot_stockout_pen + tot_late_pen
    revenue = tot_delivered * params.revenue_per_unit
    ann = 365.0 / duration_days

    return ExactOutcome(
        total_cost=total_cost * ann,
        revenue=revenue * ann,
        profit=(revenue - total_cost) * ann,
        average_delivery_time=tot_dt_weighted / max(tot_delivered, 1e-9),
        late_delivery_rate=min(late_units_total / max(tot_delivered, 1e-9), 1.0),
        service_level=min(tot_delivered / max(tot_demand, 1e-9), 1.0),
        vehicle_utilization=trips_done_all / max(trips_avail_all, 1e-9),
        inventory_utilization=tot_inv_util / duration_days,
        delivered_units=tot_delivered * ann,
        lost_units=tot_lost * ann,
        cost_transport=tot_transport * ann,
        cost_warehouse=cost_wh * ann,
        cost_vehicle_fixed=cost_veh_fixed * ann,
        cost_holding=tot_holding * ann,
    )

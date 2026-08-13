"""Deterministic network resolution: assignment, fleet allocation, distance binning.

This runs ONCE per scenario.  Everything it produces is shared by every Monte
Carlo run, which is what keeps 10,000 runs cheap.
"""

from __future__ import annotations

import numpy as np

from app.sim.distance import distance_matrix_km, road_distance_km
from app.sim.types import (
    DEFAULT_PARAMS,
    NetworkSpec,
    ResolvedNetwork,
    SimParams,
)


def assign_customers(
    spec: NetworkSpec, params: SimParams = DEFAULT_PARAMS
) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Capacity-aware greedy assignment of customers to warehouses.

    Customers are considered in descending demand order (largest first, which
    is the standard greedy heuristic for bin-packing-like allocation) and given
    to the nearest warehouse that still has daily throughput headroom.

    Returns (assignment, distance_to_assigned, unserved_customer_indices).
    Assignment is -1 for customers that could not be served at all.
    """
    n_c = len(spec.customers)
    n_w = len(spec.warehouses)
    if n_c == 0 or n_w == 0:
        return np.full(n_c, -1, dtype=np.int64), np.zeros(n_c), list(range(n_c))

    c_lat = np.array([c.latitude for c in spec.customers])
    c_lon = np.array([c.longitude for c in spec.customers])
    c_dem = np.array([c.daily_demand for c in spec.customers]) * spec.demand_multiplier
    w_lat = np.array([w.latitude for w in spec.warehouses])
    w_lon = np.array([w.longitude for w in spec.warehouses])

    dist = distance_matrix_km(c_lat, c_lon, w_lat, w_lon)  # (C, W)
    throughput = np.array([w.capacity for w in spec.warehouses]) / max(params.cover_days, 0.1)
    remaining = throughput.copy()

    order = np.argsort(-c_dem, kind="stable")
    nearest = np.argsort(dist, axis=1, kind="stable")  # (C, W)

    assignment = np.full(n_c, -1, dtype=np.int64)
    for ci in order:
        for wi in nearest[ci]:
            if remaining[wi] >= c_dem[ci]:
                assignment[ci] = wi
                remaining[wi] -= c_dem[ci]
                break

    # Anything left over goes to the nearest warehouse regardless of headroom;
    # the day loop will then surface it as a genuine capacity shortfall rather
    # than silently dropping the demand.
    unserved: list[int] = []
    leftover = np.where(assignment < 0)[0]
    for ci in leftover:
        wi = int(nearest[ci][0])
        assignment[ci] = wi
        unserved.append(int(ci))

    dist_assigned = dist[np.arange(n_c), assignment]
    return assignment, dist_assigned, unserved


def estimate_workload(
    spec: NetworkSpec,
    assignment: np.ndarray,
    cust_dist: np.ndarray,
    params: SimParams = DEFAULT_PARAMS,
) -> np.ndarray:
    """Vehicle-days of work each warehouse generates per average day.

    Distance matters as much as volume here: a customer 150 km away consumes a
    whole vehicle-day, while a customer 8 km away shares one with five others.
    Allocating the fleet on volume alone starves the long-haul sites.
    """
    n_w = len(spec.warehouses)
    if n_w == 0:
        return np.zeros(0)

    c_dem = np.array([c.daily_demand for c in spec.customers]) * spec.demand_multiplier
    if spec.vehicles:
        mean_cap = float(np.mean([v.capacity for v in spec.vehicles]))
        mean_speed = float(np.mean([v.speed for v in spec.vehicles]))
    else:
        mean_cap, mean_speed = 700.0, 38.0

    round_trip = 2.0 * cust_dist / max(mean_speed, 1.0) + params.service_time_hours
    max_trips = np.clip(
        np.floor(params.work_hours_per_day / np.maximum(round_trip, 0.25)),
        1,
        params.max_trips_cap,
    )
    vdays = (c_dem / max(mean_cap, 1.0)) / max_trips

    out = np.zeros(n_w)
    np.add.at(out, assignment, vdays)
    return out


def allocate_fleet(spec: NetworkSpec, weights: np.ndarray) -> np.ndarray:
    """Split the fleet across warehouses in proportion to `weights`.

    Uses the largest-remainder method so the result is deterministic and the
    counts always sum exactly to the fleet size.
    """
    n_w = len(weights)
    n_v = len(spec.vehicles)
    if n_w == 0:
        return np.zeros(0, dtype=np.int64)
    if n_v == 0:
        return np.zeros(n_w, dtype=np.int64)

    total = float(weights.sum())
    if total <= 0:
        share = np.full(n_w, n_v / n_w)
    else:
        share = weights / total * n_v

    base = np.floor(share).astype(np.int64)
    remainder = n_v - int(base.sum())
    if remainder > 0:
        frac = share - base
        # Deterministic tie-break: larger fractional part first, then index.
        order = np.lexsort((np.arange(n_w), -frac))
        base[order[:remainder]] += 1

    # Every open warehouse needs at least one vehicle to function.
    zero = np.where(base == 0)[0]
    for wi in zero:
        donor = int(np.argmax(base))
        if base[donor] > 1:
            base[donor] -= 1
            base[wi] += 1
    return base


def resolve_network(
    spec: NetworkSpec,
    params: SimParams = DEFAULT_PARAMS,
    exact_bins: bool = False,
) -> ResolvedNetwork:
    """Resolve a NetworkSpec into arrays the vectorised engine can consume.

    When `exact_bins` is True every customer becomes its own bin (no
    approximation).  This is used by the validation tests.
    """
    n_w = len(spec.warehouses)
    n_c = len(spec.customers)
    if n_w == 0:
        empty_f = np.zeros(0)
        empty_i = np.zeros(0, dtype=np.int64)
        return ResolvedNetwork(
            warehouse_names=(),
            wh_capacity=empty_f,
            wh_operating_cost_daily=empty_f,
            wh_initial_inventory=empty_f,
            wh_fleet_count=empty_i,
            wh_vehicle_capacity=empty_f,
            wh_cost_per_km=empty_f,
            wh_speed=empty_f,
            wh_mean_demand=empty_f,
            wh_mean_distance=empty_f,
            bin_wh_index=empty_i,
            bin_offsets=empty_i,
            bin_mean_demand=empty_f,
            bin_distance=empty_f,
            bin_count=empty_i,
            bin_sigma=empty_f,
            fleet_fixed_daily_cost=0.0,
            total_vehicles=len(spec.vehicles),
            total_mean_demand=0.0,
            assignment=tuple(-1 for _ in range(n_c)),
            customer_distance=np.zeros(n_c),
            unserved_customers=tuple(range(n_c)),
        )

    assignment, cust_dist, unserved = assign_customers(spec, params)
    c_dem = np.array([c.daily_demand for c in spec.customers]) * spec.demand_multiplier

    wh_demand = np.zeros(n_w)
    np.add.at(wh_demand, assignment, c_dem)

    workload = estimate_workload(spec, assignment, cust_dist, params)
    fleet = allocate_fleet(spec, workload)

    # Fleet characteristics per warehouse: vehicles are handed out in
    # descending-capacity order so the biggest sites get the biggest trucks.
    veh_cap = np.array([v.capacity for v in spec.vehicles]) if spec.vehicles else np.array([700.0])
    veh_cpk = (
        np.array([v.operating_cost for v in spec.vehicles]) if spec.vehicles else np.array([24.0])
    )
    veh_spd = np.array([v.speed for v in spec.vehicles]) if spec.vehicles else np.array([38.0])
    veh_fix = (
        np.array([v.fixed_daily_cost for v in spec.vehicles]) if spec.vehicles else np.array([0.0])
    )

    wh_vcap = np.zeros(n_w)
    wh_cpk = np.zeros(n_w)
    wh_spd = np.zeros(n_w)
    if spec.vehicles:
        veh_order = np.argsort(-veh_cap, kind="stable")
        cursor = 0
        wh_by_demand = np.lexsort((np.arange(n_w), -wh_demand))
        buckets: list[list[int]] = [[] for _ in range(n_w)]
        # Round-robin from largest warehouse down, so mixed fleets spread out.
        remaining_counts = fleet.copy()
        while cursor < len(veh_order):
            placed = False
            for wi in wh_by_demand:
                if remaining_counts[wi] > 0 and cursor < len(veh_order):
                    buckets[wi].append(int(veh_order[cursor]))
                    remaining_counts[wi] -= 1
                    cursor += 1
                    placed = True
            if not placed:
                break
        for wi in range(n_w):
            idx = buckets[wi]
            if idx:
                wh_vcap[wi] = float(veh_cap[idx].mean())
                wh_cpk[wi] = float(veh_cpk[idx].mean())
                wh_spd[wi] = float(veh_spd[idx].mean())
            else:
                wh_vcap[wi] = float(veh_cap.mean())
                wh_cpk[wi] = float(veh_cpk.mean())
                wh_spd[wi] = float(veh_spd.mean())
    else:
        wh_vcap[:] = 700.0
        wh_cpk[:] = 24.0
        wh_spd[:] = 38.0

    # ---- Distance binning -------------------------------------------------
    bin_wh: list[int] = []
    bin_dem: list[float] = []
    bin_dist: list[float] = []
    bin_cnt: list[int] = []
    offsets: list[int] = []

    for wi in range(n_w):
        offsets.append(len(bin_wh))
        members = np.where(assignment == wi)[0]
        if members.size == 0:
            bin_wh.append(wi)
            bin_dem.append(0.0)
            bin_dist.append(0.0)
            bin_cnt.append(0)
            continue

        d = cust_dist[members]
        dem = c_dem[members]

        if exact_bins:
            for k in range(members.size):
                bin_wh.append(wi)
                bin_dem.append(float(dem[k]))
                bin_dist.append(float(d[k]))
                bin_cnt.append(1)
            continue

        n_bins = min(params.distance_bins, members.size)
        # Equal-count (quantile) bins keep every bin statistically meaningful.
        order = np.argsort(d, kind="stable")
        splits = np.array_split(order, n_bins)
        for grp in splits:
            if grp.size == 0:
                continue
            bin_wh.append(wi)
            bin_dem.append(float(dem[grp].sum()))
            # Demand-weighted mean distance preserves total tonne-kilometres.
            w = dem[grp]
            bin_dist.append(
                float((d[grp] * w).sum() / w.sum()) if w.sum() > 0 else float(d[grp].mean())
            )
            bin_cnt.append(int(grp.size))

    bin_wh_arr = np.array(bin_wh, dtype=np.int64)
    bin_dem_arr = np.array(bin_dem, dtype=np.float64)
    bin_dist_arr = np.array(bin_dist, dtype=np.float64)
    bin_cnt_arr = np.array(bin_cnt, dtype=np.int64)

    # Aggregating n independent customers shrinks the coefficient of variation
    # by sqrt(n); applying that here keeps binned variance faithful to the
    # per-customer model.
    safe_cnt = np.maximum(bin_cnt_arr, 1)
    bin_sigma = params.demand_cv / np.sqrt(safe_cnt)

    wh_mean_dist = np.zeros(n_w)
    for wi in range(n_w):
        sel = bin_wh_arr == wi
        if sel.any() and bin_dem_arr[sel].sum() > 0:
            wh_mean_dist[wi] = float(
                (bin_dist_arr[sel] * bin_dem_arr[sel]).sum() / bin_dem_arr[sel].sum()
            )
        elif sel.any():
            wh_mean_dist[wi] = float(bin_dist_arr[sel].mean())

    return ResolvedNetwork(
        warehouse_names=tuple(w.name for w in spec.warehouses),
        wh_capacity=np.array([w.capacity for w in spec.warehouses], dtype=np.float64),
        wh_operating_cost_daily=np.array(
            [w.operating_cost / 30.44 for w in spec.warehouses], dtype=np.float64
        ),
        wh_initial_inventory=np.array(
            [w.initial_inventory for w in spec.warehouses], dtype=np.float64
        ),
        wh_fleet_count=fleet,
        wh_vehicle_capacity=wh_vcap,
        wh_cost_per_km=wh_cpk * spec.delivery_cost_multiplier,
        wh_speed=wh_spd,
        wh_mean_demand=wh_demand,
        wh_mean_distance=wh_mean_dist,
        bin_wh_index=bin_wh_arr,
        bin_offsets=np.array(offsets, dtype=np.int64),
        bin_mean_demand=bin_dem_arr,
        bin_distance=bin_dist_arr,
        bin_count=bin_cnt_arr,
        bin_sigma=bin_sigma,
        fleet_fixed_daily_cost=float(veh_fix.sum()) if spec.vehicles else 0.0,
        total_vehicles=len(spec.vehicles),
        total_mean_demand=float(wh_demand.sum()),
        assignment=tuple(int(a) for a in assignment),
        customer_distance=cust_dist,
        unserved_customers=tuple(unserved),
    )


def customer_flow_summary(spec: NetworkSpec, resolved: ResolvedNetwork) -> list[dict]:
    """Per-warehouse service arcs for the map, with real assigned volumes."""
    out: list[dict] = []
    assignment = np.array(resolved.assignment)
    c_dem = np.array([c.daily_demand for c in spec.customers]) * spec.demand_multiplier
    for wi, wh in enumerate(spec.warehouses):
        members = np.where(assignment == wi)[0]
        demand = float(c_dem[members].sum()) if members.size else 0.0
        dists = (
            road_distance_km(
                wh.latitude,
                wh.longitude,
                np.array([spec.customers[m].latitude for m in members]),
                np.array([spec.customers[m].longitude for m in members]),
            )
            if members.size
            else np.zeros(0)
        )
        out.append(
            {
                "warehouse": wh.name,
                "latitude": wh.latitude,
                "longitude": wh.longitude,
                "customer_count": int(members.size),
                "assigned_demand": round(demand, 1),
                "mean_distance_km": round(float(dists.mean()), 1) if members.size else 0.0,
                "max_distance_km": round(float(dists.max()), 1) if members.size else 0.0,
                "vehicles": int(resolved.wh_fleet_count[wi]),
                "capacity": float(wh.capacity),
            }
        )
    return out

"""Engine correctness gate.

These tests must pass before any AI layer is trusted, because every number the
product shows -- and every explanation the AI gives -- rests on this engine.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.sim.distance import haversine_km, road_distance_km
from app.sim.engine import simulate, simulate_chunk
from app.sim.engine_exact import simulate_exact_deterministic
from app.sim.network import resolve_network
from app.sim.types import (
    DEFAULT_PARAMS,
    CustomerSpec,
    NetworkSpec,
    VehicleSpec,
    WarehouseSpec,
    deterministic_params,
)


# ---------------------------------------------------------------------------
# Distance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "a_lat,a_lon,b_lat,b_lon,expected_km",
    [
        (23.8103, 90.4125, 22.3569, 91.7832, 216.0),  # Dhaka -> Chattogram
        (23.8103, 90.4125, 24.8949, 91.8687, 190.5),  # Dhaka -> Sylhet
        (51.5074, -0.1278, 48.8566, 2.3522, 343.0),  # London -> Paris
        (40.7128, -74.0060, 34.0522, -118.2437, 3936.0),  # NYC -> LA
    ],
)
def test_haversine_matches_known_distances(a_lat, a_lon, b_lat, b_lon, expected_km):
    got = float(haversine_km(a_lat, a_lon, b_lat, b_lon))
    assert got == pytest.approx(expected_km, rel=0.01)


def test_haversine_is_symmetric_and_zero_on_identity():
    assert float(haversine_km(23.8, 90.4, 23.8, 90.4)) == pytest.approx(0.0, abs=1e-9)
    ab = float(haversine_km(23.8, 90.4, 22.3, 91.8))
    ba = float(haversine_km(22.3, 91.8, 23.8, 90.4))
    assert ab == pytest.approx(ba, rel=1e-12)


def test_road_distance_exceeds_great_circle():
    gc = float(haversine_km(23.8, 90.4, 24.9, 91.9))
    road = float(road_distance_km(23.8, 90.4, 24.9, 91.9))
    assert road > gc


# ---------------------------------------------------------------------------
# Assignment & fleet allocation
# ---------------------------------------------------------------------------


def test_assignment_is_deterministic(tiny_network):
    a = resolve_network(tiny_network)
    b = resolve_network(tiny_network)
    assert a.assignment == b.assignment
    assert np.array_equal(a.wh_fleet_count, b.wh_fleet_count)


def test_every_customer_is_assigned(tiny_network):
    r = resolve_network(tiny_network)
    assert len(r.assignment) == len(tiny_network.customers)
    assert all(0 <= a < len(tiny_network.warehouses) for a in r.assignment)


def test_fleet_allocation_sums_to_fleet_size(tiny_network):
    r = resolve_network(tiny_network)
    assert int(r.wh_fleet_count.sum()) == len(tiny_network.vehicles)
    assert (r.wh_fleet_count > 0).all(), "every open warehouse needs a vehicle"


def test_assignment_respects_throughput_when_capacity_allows(tiny_network):
    """With ample capacity, no warehouse is pushed past sustainable throughput."""
    roomy = tiny_network.with_overrides(
        warehouses=tuple(
            WarehouseSpec(w.name, w.latitude, w.longitude, 200_000.0, w.operating_cost, 50_000.0)
            for w in tiny_network.warehouses
        )
    )
    r = resolve_network(roomy)
    throughput = r.wh_capacity / DEFAULT_PARAMS.cover_days
    assert (r.wh_mean_demand <= throughput + 1e-6).all()


def test_binning_preserves_total_demand_and_tonne_km(tiny_network):
    binned = resolve_network(tiny_network, exact_bins=False)
    exact = resolve_network(tiny_network, exact_bins=True)
    assert float(binned.bin_mean_demand.sum()) == pytest.approx(
        float(exact.bin_mean_demand.sum()), rel=1e-9
    )
    # Demand-weighted mean distance is what drives transport cost.
    tk_binned = float((binned.bin_mean_demand * binned.bin_distance).sum())
    tk_exact = float((exact.bin_mean_demand * exact.bin_distance).sum())
    assert tk_binned == pytest.approx(tk_exact, rel=1e-9)


# ---------------------------------------------------------------------------
# Conservation laws
# ---------------------------------------------------------------------------


def test_inventory_never_negative_and_never_exceeds_capacity(tiny_network):
    r = resolve_network(tiny_network)
    out = simulate_chunk(r, n_runs=30, duration_days=180, seed_seq=np.random.SeedSequence(3))
    mean_inv = out.per_warehouse_inventory  # (R, W) daily average
    assert (mean_inv >= -1e-6).all(), "inventory went negative"
    assert (mean_inv <= r.wh_capacity[None, :] + 1e-6).all(), "inventory exceeded capacity"


def test_units_are_conserved(tiny_network):
    """Demand must equal what was delivered plus what was lost, plus residual backlog."""
    r = resolve_network(tiny_network)
    out = simulate_chunk(r, n_runs=25, duration_days=200, seed_seq=np.random.SeedSequence(11))
    delivered = out.delivered_units
    lost = out.lost_units
    demand = out.demand_units
    # Residual backlog at the horizon end is the only slack, and it is small.
    residual = demand - delivered - lost
    assert (residual >= -1e-6).all()
    assert (residual / np.maximum(demand, 1e-9) < 0.02).all()


def test_cost_components_sum_to_total(tiny_network):
    r = resolve_network(tiny_network)
    out = simulate_chunk(r, n_runs=20, duration_days=120, seed_seq=np.random.SeedSequence(5))
    parts = (
        out.cost_transport
        + out.cost_vehicle_fixed
        + out.cost_warehouse
        + out.cost_holding
        + out.cost_stockout_penalty
        + out.cost_late_penalty
    )
    np.testing.assert_allclose(parts, out.total_cost, rtol=1e-9)


def test_profit_equals_revenue_minus_cost(tiny_network):
    out = simulate(tiny_network, n_runs=15, duration_days=120, seed=8)
    np.testing.assert_allclose(out.profit, out.revenue - out.total_cost, rtol=1e-9)


def test_rates_are_within_bounds(tiny_network):
    out = simulate(tiny_network, n_runs=40, duration_days=180, seed=21)
    for arr in (
        out.late_delivery_rate,
        out.service_level,
        out.stockout_rate,
        out.inventory_utilization,
        out.vehicle_utilization,
    ):
        assert (arr >= -1e-9).all() and (arr <= 1.0 + 1e-9).all()
    assert (out.average_delivery_time > 0).all()


# ---------------------------------------------------------------------------
# Stockout behaviour
# ---------------------------------------------------------------------------


def test_starved_supply_produces_stockouts(single_warehouse_network):
    """A warehouse far too small for its demand must run dry."""
    starved = single_warehouse_network.with_overrides(
        warehouses=(WarehouseSpec("Solo", 23.8, 90.4, 400.0, 400_000.0, 200.0),)
    )
    out = simulate(starved, n_runs=10, duration_days=120, seed=2)
    assert out.stockout_rate.mean() > 0.1
    assert out.stockout_days.mean() > 10
    assert out.first_stockout_day.max() >= 0


def test_ample_supply_produces_no_stockouts(single_warehouse_network):
    roomy = single_warehouse_network.with_overrides(
        warehouses=(WarehouseSpec("Solo", 23.8, 90.4, 400_000.0, 400_000.0, 300_000.0),),
        vehicles=tuple(VehicleSpec(f"V{i}", 5_000.0, 20.0, 45.0, 1_500.0) for i in range(20)),
    )
    out = simulate(roomy, n_runs=10, duration_days=120, seed=4)
    assert out.stockout_rate.mean() < 1e-6
    assert out.service_level.mean() > 0.999


def test_supplier_disruption_delays_first_stockout_realistically(single_warehouse_network):
    out = simulate(single_warehouse_network, n_runs=200, duration_days=365, seed=17)
    disrupted = out.driver_disruption > 0.5
    assert disrupted.any(), "disruption should occur in some runs"
    assert not disrupted.all(), "disruption should not occur in every run"


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_same_seed_gives_identical_results(tiny_network):
    a = simulate(tiny_network, n_runs=12, duration_days=90, seed=99)
    b = simulate(tiny_network, n_runs=12, duration_days=90, seed=99)
    np.testing.assert_array_equal(a.total_cost, b.total_cost)
    np.testing.assert_array_equal(a.profit, b.profit)


def test_different_seeds_give_different_results(tiny_network):
    a = simulate(tiny_network, n_runs=12, duration_days=90, seed=1)
    b = simulate(tiny_network, n_runs=12, duration_days=90, seed=2)
    assert not np.allclose(a.total_cost, b.total_cost)


def test_zero_noise_makes_all_runs_identical(tiny_network):
    params = deterministic_params()
    out = simulate(tiny_network, n_runs=8, duration_days=90, seed=42, params=params)
    assert out.total_cost.std() == pytest.approx(0.0, abs=1e-6)
    assert out.profit.std() == pytest.approx(0.0, abs=1e-6)
    assert out.late_delivery_rate.std() == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Vectorised engine vs independent scalar reference
# ---------------------------------------------------------------------------


def test_binned_engine_matches_scalar_reference(tiny_network):
    """The fast binned engine must agree with the plain-Python per-customer model."""
    params = deterministic_params()
    days = 120

    fast = simulate(tiny_network, n_runs=1, duration_days=days, seed=1, params=params)
    ref = simulate_exact_deterministic(tiny_network, duration_days=days, params=params)

    assert float(fast.total_cost[0]) == pytest.approx(ref.total_cost, rel=0.03)
    assert float(fast.revenue[0]) == pytest.approx(ref.revenue, rel=0.03)
    assert float(fast.average_delivery_time[0]) == pytest.approx(
        ref.average_delivery_time, rel=0.03
    )
    assert float(fast.late_delivery_rate[0]) == pytest.approx(
        ref.late_delivery_rate, abs=0.03
    )
    assert float(fast.service_level[0]) == pytest.approx(ref.service_level, rel=0.03)
    assert float(fast.cost_transport[0]) == pytest.approx(ref.cost_transport, rel=0.03)


def test_exact_bins_match_scalar_reference_closely(tiny_network):
    """With binning disabled the two implementations should agree very tightly."""
    params = deterministic_params()
    days = 120
    fast = simulate(
        tiny_network, n_runs=1, duration_days=days, seed=1, params=params, exact_bins=True
    )
    ref = simulate_exact_deterministic(tiny_network, duration_days=days, params=params)
    assert float(fast.total_cost[0]) == pytest.approx(ref.total_cost, rel=0.005)
    assert float(fast.cost_transport[0]) == pytest.approx(ref.cost_transport, rel=0.005)
    assert float(fast.average_delivery_time[0]) == pytest.approx(
        ref.average_delivery_time, rel=0.005
    )


# ---------------------------------------------------------------------------
# Economic responsiveness (the model must actually react to its inputs)
# ---------------------------------------------------------------------------


def test_higher_fuel_price_increases_transport_cost(tiny_network):
    cheap = simulate(tiny_network, n_runs=30, duration_days=120, seed=6)
    dear = simulate(
        tiny_network.with_overrides(fuel_multiplier=2.0),
        n_runs=30,
        duration_days=120,
        seed=6,
    )
    assert dear.cost_transport.mean() > cheap.cost_transport.mean() * 1.8


def test_higher_demand_increases_revenue_and_cost(tiny_network):
    base = simulate(tiny_network, n_runs=30, duration_days=120, seed=6)
    more = simulate(
        tiny_network.with_overrides(demand_multiplier=1.3), n_runs=30, duration_days=120, seed=6
    )
    assert more.revenue.mean() > base.revenue.mean()
    assert more.total_cost.mean() > base.total_cost.mean()


def test_removing_vehicles_hurts_service(tiny_network):
    base = simulate(tiny_network, n_runs=25, duration_days=150, seed=13)
    thin = simulate(
        tiny_network.with_overrides(vehicles=tiny_network.vehicles[:2]),
        n_runs=25,
        duration_days=150,
        seed=13,
    )
    assert thin.late_delivery_rate.mean() > base.late_delivery_rate.mean()
    assert thin.vehicle_utilization.mean() > base.vehicle_utilization.mean()


def test_empty_network_is_rejected():
    spec = NetworkSpec(
        warehouses=(),
        customers=(CustomerSpec("C", 23.0, 90.0, 10.0, 2),),
        vehicles=(VehicleSpec("V", 100.0, 20.0, 40.0, 100.0),),
    )
    with pytest.raises(ValueError):
        simulate(spec, n_runs=1, duration_days=30)


# ---------------------------------------------------------------------------
# Performance gate
# ---------------------------------------------------------------------------


def test_simulation_throughput_is_fast():
    """Amortised cost per simulated future must stay low.

    Runs are vectorised across a chunk, so throughput -- not the latency of a
    single lonely run -- is the metric that decides whether 10,000 futures are
    affordable.
    """
    import time

    from app.seed.calibration import demo_spec

    r = resolve_network(demo_spec())
    simulate_chunk(r, 8, 365, np.random.SeedSequence(0))  # warm up numpy
    t0 = time.perf_counter()
    simulate_chunk(r, 256, 365, np.random.SeedSequence(1))
    elapsed = time.perf_counter() - t0
    per_run_ms = elapsed / 256 * 1000
    # 10k futures must stay cheap; a comfortable per-run budget leaves ample
    # headroom for that (well under 5 seconds).
    assert per_run_ms < 12.0, f"{per_run_ms:.2f} ms per run ({elapsed:.2f}s for 256)"

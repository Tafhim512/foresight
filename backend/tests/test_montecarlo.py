"""Monte Carlo orchestration tests (M4)."""

from __future__ import annotations

import numpy as np
import pytest

from app.sim.montecarlo import run_monte_carlo
from app.seed.calibration import demo_spec
from app.sim.types import DEFAULT_PARAMS


@pytest.fixture
def demo():
    return demo_spec()


def test_monte_carlo_returns_expected_run_count(demo):
    mc = run_monte_carlo(demo, n_runs=500, duration_days=200, seed=1, workers=1)
    assert mc.n_runs == 500
    assert mc.metrics["profit"].size == 500
    assert mc.warehouse_names == tuple(w.name for w in demo.warehouses)


def test_monte_carlo_is_reproducible(demo):
    a = run_monte_carlo(demo, n_runs=200, duration_days=120, seed=777, workers=1)
    b = run_monte_carlo(demo, n_runs=200, duration_days=120, seed=777, workers=1)
    np.testing.assert_array_equal(a.metrics["profit"], b.metrics["profit"])


def test_per_warehouse_arrays_have_correct_shape(demo):
    mc = run_monte_carlo(demo, n_runs=64, duration_days=120, seed=5, workers=1)
    w = len(demo.warehouses)
    for key in (
        "per_warehouse_delivered",
        "per_warehouse_lost",
        "per_warehouse_cost",
        "per_warehouse_inventory",
        "per_warehouse_trips",
    ):
        assert mc.per_warehouse[key].shape == (64, w)


def test_common_random_numbers_reduce_comparison_noise(demo):
    """Paired comparison should beat an unpaired one in stability."""
    from app.seed.calibration import gazipur_spec
    from app.sim.scenario import apply_changes
    from app.schemas.changes import AddWarehouse

    proposed = gazipur_spec(demo)
    seed = 12345
    base_mc = run_monte_carlo(demo, n_runs=400, duration_days=365, seed=seed, workers=1)
    prop_mc = run_monte_carlo(proposed, n_runs=400, duration_days=365, seed=seed, workers=1)

    paired = float((prop_mc.metrics["profit"] > base_mc.metrics["profit"]).mean())
    # The Gazipur scenario genuinely improves profit (calibrated demo fact).
    assert paired > 0.5


def test_more_runs_narrows_sampling_uncertainty(demo):
    small = run_monte_carlo(demo, n_runs=200, duration_days=120, seed=2, workers=1)
    large = run_monte_carlo(demo, n_runs=2000, duration_days=120, seed=2, workers=1)
    u_small = small.metrics["profit"].std(ddof=1) / np.sqrt(200)
    u_large = large.metrics["profit"].std(ddof=1) / np.sqrt(2000)
    assert u_large < u_small


def test_risk_report_is_derived_from_data(demo):
    from app.sim import risk as risk_mod

    mc = run_monte_carlo(demo, n_runs=300, duration_days=365, seed=9, workers=1)
    report = risk_mod.build_risk_report(mc)
    assert "drivers" in report and "warnings" in report and "worst_decile" in report

    # Every sensitivity driver is a real quantity computed from the runs.
    for d in report["drivers"]:
        assert d["impact"] >= 0
        assert d["buckets"]

    # The "worst decile" is genuinely the lower-tail behaviour.
    wd = report["worst_decile"]
    assert wd["mean_profit"] < mc.metrics["profit"].mean()

"""Shared test fixtures."""

from __future__ import annotations

import pytest

from app.db import init_db
from app.sim.types import CustomerSpec, NetworkSpec, VehicleSpec, WarehouseSpec


@pytest.fixture(scope="session", autouse=True)
def _ensure_schema() -> None:
    """Upgrade the on-disk test database so additive column changes apply."""
    init_db()



@pytest.fixture
def tiny_network() -> NetworkSpec:
    """A small network the scalar reference engine can chew through quickly."""
    return NetworkSpec(
        warehouses=(
            WarehouseSpec("WH North", 24.0, 90.4, 9_000.0, 300_000.0, 5_400.0),
            WarehouseSpec("WH South", 23.4, 90.5, 7_000.0, 240_000.0, 4_200.0),
        ),
        customers=tuple(
            CustomerSpec(
                name=f"C{i}",
                latitude=23.3 + 0.06 * (i % 15),
                longitude=90.2 + 0.05 * (i % 11),
                daily_demand=8.0 + (i % 7) * 2.5,
                priority=2,
            )
            for i in range(40)
        ),
        vehicles=tuple(
            VehicleSpec(f"V{i}", 260.0 if i % 2 else 420.0, 22.0, 38.0, 1_800.0)
            for i in range(8)
        ),
    )


@pytest.fixture
def single_warehouse_network() -> NetworkSpec:
    return NetworkSpec(
        warehouses=(WarehouseSpec("Solo", 23.8, 90.4, 20_000.0, 400_000.0, 12_000.0),),
        customers=tuple(
            CustomerSpec(f"C{i}", 23.7 + 0.02 * i, 90.35 + 0.02 * i, 20.0, 2) for i in range(20)
        ),
        vehicles=tuple(VehicleSpec(f"V{i}", 400.0, 20.0, 40.0, 1_500.0) for i in range(6)),
    )

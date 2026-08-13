"""Natural-language interpreter tests (M7)."""

from __future__ import annotations

import pytest

from app.ai.interpreter import interpret
from app.schemas.changes import (
    AddVehicles,
    AddWarehouse,
    RemoveWarehouse,
    ScaleDemand,
    SetFuelPrice,
    SetWarehouseCapacity,
)

KNOWN = ["Dhaka - Tejgaon DC", "Narayanganj DC", "Chattogram DC"]


def _types(r):
    return [c.type for c in r.changes]


def test_add_warehouse_plural_and_inflected():
    r = interpret("add 5 delivery vehicles", known_warehouses=KNOWN)
    # "vehicles" must match the vehicle vocabulary.
    assert r.understood and _types(r) == ["add_vehicles"]
    assert r.changes[0].count == 5


def test_demand_grows_inflected_verb():
    r = interpret("demand grows by 20%", known_warehouses=KNOWN)
    assert r.understood
    assert _types(r) == ["scale_demand"]
    assert r.changes[0].multiplier == pytest.approx(1.2, rel=1e-6)


def test_fuel_price_up():
    r = interpret("fuel price up 30%", known_warehouses=KNOWN)
    assert r.understood and _types(r) == ["set_fuel_price"]
    assert r.changes[0].multiplier == pytest.approx(1.3, rel=1e-6)


def test_open_warehouse_in_gazipur():
    r = interpret(
        "open a warehouse in Gazipur with 25000 units capacity",
        known_warehouses=KNOWN,
    )
    assert r.understood and _types(r) == ["add_warehouse"]
    wh = r.changes[0]
    assert wh.name == "Gazipur DC"
    assert wh.latitude == pytest.approx(23.9999, abs=1e-3)
    assert wh.capacity == 25000.0


def test_close_known_warehouse():
    r = interpret("close the Chattogram DC", known_warehouses=KNOWN)
    assert r.understood and _types(r) == ["remove_warehouse"]
    assert r.changes[0].warehouse_name == "Chattogram DC"


def test_close_unknown_warehouse_asks_clarification():
    r = interpret("close the Sylhet DC", known_warehouses=KNOWN)
    assert not r.understood and r.needs_clarification
    assert any(c.field == "warehouse_name" for c in r.clarifications)


def test_warehouse_capacity_growth():
    r = interpret("expand Dhaka capacity by 50%", known_warehouses=KNOWN)
    assert r.understood and _types(r) == ["set_warehouse_capacity"]
    assert r.changes[0].multiplier == pytest.approx(1.5, rel=1e-6)


def test_unknown_intent_asks_clarification():
    r = interpret("make the business more sustainable", known_warehouses=KNOWN)
    assert not r.understood and r.needs_clarification


def test_ambiguous_location_asks_clarification():
    r = interpret("open a new warehouse near the north", known_warehouses=KNOWN)
    # "north" is not in the closed gazetteer, so it must ask rather than guess.
    assert not r.understood and r.needs_clarification
    assert any(c.field == "location" for c in r.clarifications)

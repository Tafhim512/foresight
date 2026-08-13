"""Deterministic natural-language interpreter.

This is a real parser, not a stub: it resolves a decision into validated
`ScenarioChange` objects using a verb/entity grammar plus a closed location
gazetteer.  It works with no API key and no network access.

Design rule: when the text does not contain enough information, the
interpreter asks for clarification.  It never invents a location, and any
numeric field it fills from a default is flagged in `assumed_fields` so the UI
can show the user exactly what was guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ai.gazetteer import Place, find_place
from app.ai.numbers import find_count, find_quantity_near, parse_percent
from app.schemas.changes import (
    AddVehicles,
    AddWarehouse,
    RemoveVehicles,
    RemoveWarehouse,
    ScaleDemand,
    SetDeliveryCost,
    SetFuelPrice,
    SetVehicleCapacity,
    SetWarehouseCapacity,
    SetWarehouseOperatingCost,
)

# Defaults for a mid-size regional DC, used when the user does not say.
DEFAULT_WAREHOUSE_CAPACITY = 25_000.0
DEFAULT_WAREHOUSE_COST_PER_UNIT_MONTH = 15.0
DEFAULT_VEHICLE_CAPACITY = 260.0
DEFAULT_VEHICLE_COST_PER_KM = 22.0
DEFAULT_VEHICLE_SPEED = 38.0
DEFAULT_VEHICLE_FIXED_DAILY = 1_600.0

ADD_VERBS = ("open", "opens", "add", "adds", "build", "builds", "set up", "setup", "create", "creates", "launch", "establish", "put")
REMOVE_VERBS = ("close", "closes", "remove", "removes", "shut", "shutter", "shuts", "delete", "drop", "eliminate", "get rid of")
INCREASE_VERBS = ("increase", "increases", "expand", "expands", "raise", "raises", "grow", "grows", "boost", "boosts", "double", "scale up", "upgrade", "upgrades", "scales")
DECREASE_VERBS = ("decrease", "decreases", "reduce", "reduces", "shrink", "shrinks", "lower", "lowers", "cut", "cuts", "halve", "halves", "scale down")

WAREHOUSE_WORDS = ("warehouse", "warehouses", "depot", "depots", "dc", "distribution centre", "distribution centres", "distribution center", "distribution centers", "hub", "hubs", "facility", "facilities")
VEHICLE_WORDS = ("vehicle", "vehicles", "truck", "trucks", "van", "vans", "lorry", "lorries", "fleet", "fleets")
DEMAND_WORDS = ("demand", "demands", "orders", "order", "sales", "sale", "volume", "volumes")
FUEL_WORDS = ("fuel", "fuels", "diesel", "petrol", "gas price")
CAPACITY_WORDS = ("capacity", "capacities", "space", "storage", "units")
COST_WORDS = ("cost", "costs", "rent", "opex", "operating", "overhead", "expense", "expenses", "per month", "monthly")
DELIVERY_COST_WORDS = ("delivery cost", "delivery costs", "shipping cost", "shipping costs", "freight", "freight cost", "transport cost", "transport costs", "per km")


@dataclass(slots=True)
class Clarification:
    field: str
    question: str
    kind: str = "text"
    options: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Interpretation:
    understood: bool
    changes: list[Any] = field(default_factory=list)
    scenario_name: str = ""
    summary: str = ""
    clarifications: list[Clarification] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    score: float = 0.0

    @property
    def needs_clarification(self) -> bool:
        return bool(self.clarifications)


def _contains(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def _first_verb(text: str, verbs: tuple[str, ...]) -> str | None:
    for v in verbs:
        if re.search(rf"\b{re.escape(v)}\b", text):
            return v
    return None


def _existing_warehouse_match(text: str, known: list[str]) -> str | None:
    """Match a warehouse the business actually has, longest name first.

    Tests whether the request text contains the warehouse's full name or its
    head (the part before a dash/paren), so "Dhaka" resolves to
    "Dhaka - Tejgaon DC".
    """
    lowered = text.lower()
    for name in sorted(known, key=len, reverse=True):
        if name.lower() in lowered:
            return name
        head = name.split("-")[0].split("(")[0].strip().lower()
        if len(head) >= 4 and head in lowered:
            return name
        # Also try each token of the request against the head.
        if len(head) >= 4 and any(head == tok for tok in lowered.split()):
            return name
    return None


def _direction_multiplier(text: str, pct: float | None) -> float | None:
    """Turn increase/decrease language into a multiplier."""
    if "double" in text:
        return 2.0
    if "halve" in text or "half" in text:
        return 0.5
    if pct is None:
        return None
    if _first_verb(text, DECREASE_VERBS) or " by -" in text or "down" in text:
        return max(1.0 - pct, 0.01)
    if _first_verb(text, INCREASE_VERBS) or "up" in text or "more" in text:
        return 1.0 + pct
    return None


def interpret(text: str, known_warehouses: list[str] | None = None) -> Interpretation:
    """Parse a decision into validated scenario changes."""
    known = known_warehouses or []
    raw = text.strip()
    lowered = raw.lower()
    if not lowered:
        return Interpretation(
            understood=False,
            clarifications=[Clarification("text", "What decision would you like to test?")],
        )

    pct = parse_percent(lowered)

    # ---- Add a warehouse -------------------------------------------------
    if _contains(lowered, WAREHOUSE_WORDS) and _first_verb(lowered, ADD_VERBS):
        place = find_place(lowered)
        if place is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "location",
                        "Which location should the new warehouse be in?",
                        kind="location",
                    )
                ],
                warnings=["No known location was found in the request."],
            )
        return _build_add_warehouse(raw, lowered, place)

    # ---- Close a warehouse ------------------------------------------------
    if _contains(lowered, WAREHOUSE_WORDS) and _first_verb(lowered, REMOVE_VERBS):
        match = _existing_warehouse_match(lowered, known)
        if match is None:
            place = find_place(lowered)
            if place is not None:
                match = _existing_warehouse_match(place.name.lower(), known)
        if match is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "warehouse_name",
                        "Which warehouse should be closed?",
                        kind="choice",
                        options=known,
                    )
                ],
            )
        return Interpretation(
            understood=True,
            changes=[RemoveWarehouse(warehouse_name=match)],
            scenario_name=f"Close {match}",
            summary=f"Close the {match} and reassign its customers to the remaining network.",
            score=0.9,
        )

    # ---- Warehouse capacity ----------------------------------------------
    if (_contains(lowered, WAREHOUSE_WORDS) or _existing_warehouse_match(lowered, known)) and _contains(lowered, CAPACITY_WORDS):
        match = _existing_warehouse_match(lowered, known)
        mult = _direction_multiplier(lowered, pct)
        absolute = find_quantity_near(raw, CAPACITY_WORDS)
        if match is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "warehouse_name",
                        "Which warehouse's capacity should change?",
                        kind="choice",
                        options=known,
                    )
                ],
            )
        if mult is None and absolute is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "capacity",
                        f"What should {match}'s new capacity be, in units?",
                        kind="number",
                    )
                ],
            )
        change = SetWarehouseCapacity(
            warehouse_name=match,
            capacity=absolute if mult is None else None,
            multiplier=mult,
        )
        detail = f"x{mult:.2f}" if mult is not None else f"{absolute:,.0f} units"
        return Interpretation(
            understood=True,
            changes=[change],
            scenario_name=f"{match} capacity {detail}",
            summary=f"Change {match} storage capacity to {detail}.",
            score=0.85,
        )

    # ---- Warehouse operating cost ----------------------------------------
    if (_contains(lowered, WAREHOUSE_WORDS) or _existing_warehouse_match(lowered, known)) and _contains(lowered, COST_WORDS):
        match = _existing_warehouse_match(lowered, known)
        mult = _direction_multiplier(lowered, pct)
        absolute = find_quantity_near(raw, COST_WORDS)
        if match is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "warehouse_name",
                        "Which warehouse's operating cost should change?",
                        kind="choice",
                        options=known,
                    )
                ],
            )
        if mult is None and absolute is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "operating_cost",
                        f"What should {match}'s monthly operating cost be?",
                        kind="number",
                    )
                ],
            )
        return Interpretation(
            understood=True,
            changes=[
                SetWarehouseOperatingCost(
                    warehouse_name=match,
                    operating_cost=absolute if mult is None else None,
                    multiplier=mult,
                )
            ],
            scenario_name=f"{match} operating cost change",
            summary=f"Change the monthly operating cost of {match}.",
            score=0.8,
        )

    # ---- Vehicles ----------------------------------------------------------
    if _contains(lowered, VEHICLE_WORDS):
        if _contains(lowered, CAPACITY_WORDS) and not _first_verb(lowered, ADD_VERBS):
            mult = _direction_multiplier(lowered, pct)
            absolute = find_quantity_near(raw, CAPACITY_WORDS)
            if mult is None and absolute is None:
                return Interpretation(
                    understood=False,
                    clarifications=[
                        Clarification(
                            "capacity", "What should each vehicle's capacity be?", kind="number"
                        )
                    ],
                )
            return Interpretation(
                understood=True,
                changes=[
                    SetVehicleCapacity(
                        capacity=absolute if mult is None else None, multiplier=mult
                    )
                ],
                scenario_name="Change vehicle capacity",
                summary="Change the carrying capacity of the fleet.",
                score=0.8,
            )

        count = find_count(raw, VEHICLE_WORDS)
        if _first_verb(lowered, ADD_VERBS) or _first_verb(lowered, INCREASE_VERBS):
            if count is None:
                return Interpretation(
                    understood=False,
                    clarifications=[
                        Clarification("count", "How many vehicles should be added?", kind="number")
                    ],
                )
            cap = find_quantity_near(raw, CAPACITY_WORDS) or DEFAULT_VEHICLE_CAPACITY
            assumed = [] if find_quantity_near(raw, CAPACITY_WORDS) else ["capacity"]
            return Interpretation(
                understood=True,
                changes=[
                    AddVehicles(
                        count=count,
                        capacity=cap,
                        operating_cost=DEFAULT_VEHICLE_COST_PER_KM,
                        speed=DEFAULT_VEHICLE_SPEED,
                        fixed_daily_cost=DEFAULT_VEHICLE_FIXED_DAILY,
                        assumed_fields=assumed + ["operating_cost", "speed", "fixed_daily_cost"],
                    )
                ],
                scenario_name=f"Add {count} vehicles",
                summary=f"Add {count} vehicles of {cap:,.0f} units capacity to the fleet.",
                score=0.85,
            )
        if _first_verb(lowered, REMOVE_VERBS) or _first_verb(lowered, DECREASE_VERBS):
            if count is None:
                return Interpretation(
                    understood=False,
                    clarifications=[
                        Clarification(
                            "count", "How many vehicles should be removed?", kind="number"
                        )
                    ],
                )
            return Interpretation(
                understood=True,
                changes=[RemoveVehicles(count=count)],
                scenario_name=f"Remove {count} vehicles",
                summary=f"Remove {count} vehicles from the fleet.",
                score=0.85,
            )

    # ---- Delivery cost -----------------------------------------------------
    if _contains(lowered, DELIVERY_COST_WORDS):
        mult = _direction_multiplier(lowered, pct)
        if mult is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "multiplier",
                        "By how much should delivery cost change? (e.g. 'up 15%')",
                        kind="number",
                    )
                ],
            )
        return Interpretation(
            understood=True,
            changes=[SetDeliveryCost(multiplier=mult)],
            scenario_name=f"Delivery cost x{mult:.2f}",
            summary=f"Change per-kilometre delivery cost by a factor of {mult:.2f}.",
            score=0.8,
        )

    # ---- Fuel --------------------------------------------------------------
    if _contains(lowered, FUEL_WORDS):
        mult = _direction_multiplier(lowered, pct)
        if mult is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "multiplier",
                        "By how much should fuel price change? (e.g. 'up 30%')",
                        kind="number",
                    )
                ],
            )
        return Interpretation(
            understood=True,
            changes=[SetFuelPrice(multiplier=mult)],
            scenario_name=f"Fuel price x{mult:.2f}",
            summary=f"Change fuel price by a factor of {mult:.2f}.",
            score=0.85,
        )

    # ---- Demand ------------------------------------------------------------
    if _contains(lowered, DEMAND_WORDS):
        mult = _direction_multiplier(lowered, pct)
        if mult is None:
            return Interpretation(
                understood=False,
                clarifications=[
                    Clarification(
                        "multiplier",
                        "By how much should demand change? (e.g. 'grows 20%')",
                        kind="number",
                    )
                ],
            )
        return Interpretation(
            understood=True,
            changes=[ScaleDemand(multiplier=mult)],
            scenario_name=f"Demand x{mult:.2f}",
            summary=f"Change customer demand across the network by a factor of {mult:.2f}.",
            score=0.85,
        )

    return Interpretation(
        understood=False,
        clarifications=[
            Clarification(
                "action",
                "What kind of change would you like to test?",
                kind="choice",
                options=[
                    "Open a warehouse",
                    "Close a warehouse",
                    "Change warehouse capacity",
                    "Add or remove vehicles",
                    "Change demand",
                    "Change fuel price",
                ],
            )
        ],
        warnings=["The request did not match any supported decision type."],
    )


def _build_add_warehouse(raw: str, lowered: str, place: Place) -> Interpretation:
    capacity = find_quantity_near(raw, CAPACITY_WORDS)
    cost = find_quantity_near(raw, COST_WORDS)

    assumed: list[str] = []
    if capacity is None:
        capacity = DEFAULT_WAREHOUSE_CAPACITY
        assumed.append("capacity")
    if cost is None:
        cost = round(capacity * DEFAULT_WAREHOUSE_COST_PER_UNIT_MONTH, -3)
        assumed.append("operating_cost")

    name = f"{place.name} DC"
    change = AddWarehouse(
        name=name,
        latitude=place.latitude,
        longitude=place.longitude,
        capacity=capacity,
        operating_cost=cost,
        assumed_fields=assumed,
    )
    warnings: list[str] = []
    if assumed:
        warnings.append(
            "Some values were not stated and have been filled with typical figures - "
            "please check them before simulating."
        )
    return Interpretation(
        understood=True,
        changes=[change],
        scenario_name=f"Open {name}",
        summary=(
            f"Open a new distribution centre in {place.name} with "
            f"{capacity:,.0f} units of capacity, costing {cost:,.0f} per month."
        ),
        warnings=warnings,
        score=0.95,
    )

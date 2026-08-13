"""Business economics: the money assumptions behind every simulated figure.

The engine needs a contribution margin, a holding cost, a stockout penalty and a
late-delivery penalty before it can turn simulated events into money.  For a real
distributor these dominate the answer, so they must be *the business's own
numbers* whenever the business has supplied them.

When a field is NULL on the business, the documented engine default is used and
the value is reported as an ASSUMPTION everywhere it is shown - never as fact.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from app.models import Business
from app.sim.types import DEFAULT_PARAMS, SimParams


@dataclass(frozen=True, slots=True)
class EconomicField:
    key: str  # attribute on Business and on SimParams
    label: str
    unit: str  # "currency_per_unit" | "currency_per_order" | "units" | "hours"
    note: str
    minimum: float
    maximum: float
    material: bool  # does it move money materially?


ECONOMIC_FIELDS: tuple[EconomicField, ...] = (
    EconomicField(
        key="revenue_per_unit",
        label="Gross contribution per unit delivered",
        unit="currency_per_unit",
        note=(
            "Revenue minus cost of goods, per unit actually delivered. This sets the "
            "value of every unit the network moves, so it drives profit directly."
        ),
        minimum=0.01,
        maximum=1_000_000.0,
        material=True,
    ),
    EconomicField(
        key="holding_cost_per_unit_day",
        label="Inventory holding cost per unit per day",
        unit="currency_per_unit",
        note="Capital, storage and shrinkage cost of holding one unit for one day.",
        minimum=0.0,
        maximum=10_000.0,
        material=True,
    ),
    EconomicField(
        key="stockout_penalty_per_unit",
        label="Cost of a lost sale, per unit",
        unit="currency_per_unit",
        note="What it costs you when demand arrives and there is no stock to serve it.",
        minimum=0.0,
        maximum=1_000_000.0,
        material=True,
    ),
    EconomicField(
        key="late_penalty_per_order",
        label="Cost of a late delivery, per order",
        unit="currency_per_order",
        note="Penalties, redelivery and goodwill cost of one order arriving late.",
        minimum=0.0,
        maximum=1_000_000.0,
        material=True,
    ),
    EconomicField(
        key="units_per_order",
        label="Units per order",
        unit="units",
        note="Average order size. Converts unit volumes into order counts.",
        minimum=0.1,
        maximum=100_000.0,
        material=False,
    ),
    EconomicField(
        key="late_threshold_hours",
        label="Hours after which a delivery counts as late",
        unit="hours",
        note="Your service promise. Deliveries slower than this are counted as late.",
        minimum=1.0,
        maximum=336.0,
        material=True,
    ),
)

ECONOMIC_KEYS: tuple[str, ...] = tuple(f.key for f in ECONOMIC_FIELDS)
FIELD_BY_KEY: dict[str, EconomicField] = {f.key: f for f in ECONOMIC_FIELDS}


def default_for(key: str) -> float:
    return float(getattr(DEFAULT_PARAMS, key))


def economics_of(business: Business | None) -> dict[str, dict[str, Any]]:
    """Report, per economic field, the value in force and where it came from."""
    out: dict[str, dict[str, Any]] = {}
    for field in ECONOMIC_FIELDS:
        supplied = getattr(business, field.key, None) if business is not None else None
        out[field.key] = {
            "key": field.key,
            "label": field.label,
            "unit": field.unit,
            "note": field.note,
            "value": float(supplied) if supplied is not None else default_for(field.key),
            "supplied_by_business": supplied is not None,
            "source": "your data" if supplied is not None else "engine default",
            "material": field.material,
            "minimum": field.minimum,
            "maximum": field.maximum,
        }
    return out


def params_for_business(
    business: Business | None, overrides: dict[str, float] | None = None
) -> SimParams:
    """Build the SimParams actually used for this business.

    `overrides` lets a decision run with edited assumptions without mutating the
    stored business record.
    """
    values: dict[str, float] = {}
    for field in ECONOMIC_FIELDS:
        supplied = getattr(business, field.key, None) if business is not None else None
        if supplied is not None:
            values[field.key] = float(supplied)
    for key, value in (overrides or {}).items():
        if key in FIELD_BY_KEY and value is not None:
            field = FIELD_BY_KEY[key]
            values[key] = float(min(max(float(value), field.minimum), field.maximum))
    if not values:
        return DEFAULT_PARAMS
    return replace(DEFAULT_PARAMS, **values)


def params_overrides_from_assumptions(assumptions: list[dict[str, Any]]) -> dict[str, float]:
    """Extract economics overrides from an edited assumption list."""
    out: dict[str, float] = {}
    for item in assumptions:
        target = item.get("target") or {}
        if target.get("kind") == "economics":
            key = target.get("field")
            value = item.get("value")
            if key in FIELD_BY_KEY and isinstance(value, (int, float)):
                out[key] = float(value)
    return out

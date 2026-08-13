"""The assumption engine.

Every consequential number that feeds a decision is classified and shown to the
user *before* anything is simulated:

  KNOWN      - taken from the business's own data, or stated in the request.
  ESTIMATED  - derived by Foresight from the business's data (the derivation is
               named, so it can be checked).
  ASSUMED    - a documented engine default, used because nothing was supplied.
  UNKNOWN    - genuine uncertainty that cannot be estimated from the data. These
               are not guessed: they are modelled as distributions across the
               simulated futures, and the parameters are disclosed.

Editable assumptions carry a `target` that says exactly where an edit is written
back to, so "edit assumptions" is a real operation on the simulated model rather
than a decorative form.  Every edit is re-validated through the typed change
schema before it can reach the engine.

Materiality is deliberately NOT asserted here.  Which assumptions matter is
measured after simulation by the sensitivity sweep (see `sensitivity.py`).
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import numpy as np

from app.decide.economics import ECONOMIC_FIELDS, economics_of
from app.models import Business, Customer, Vehicle, Warehouse
from app.sim.distance import road_distance_km
from app.sim.types import DEFAULT_PARAMS

KNOWN = "known"
ESTIMATED = "estimated"
ASSUMED = "assumed"
UNKNOWN = "unknown"

CATCHMENT_KM = 40.0


@dataclass(slots=True)
class Assumption:
    key: str
    label: str
    value: Any
    unit: str
    classification: str
    source: str
    note: str = ""
    editable: bool = False
    sweepable: bool = False
    target: dict[str, Any] | None = None
    minimum: float | None = None
    maximum: float | None = None
    display: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Change-derived assumptions
# ---------------------------------------------------------------------------

# field -> (label, unit, min, max, sweepable)
_CHANGE_FIELDS: dict[str, dict[str, tuple[str, str, float, float, bool]]] = {
    "add_warehouse": {
        "capacity": ("New site storage capacity", "units", 100.0, 10_000_000.0, True),
        "operating_cost": ("New site operating cost", "currency_per_month", 0.0, 1e9, True),
        "initial_inventory_ratio": (
            "Opening stock as a share of capacity",
            "ratio",
            0.0,
            1.0,
            False,
        ),
    },
    "set_warehouse_capacity": {
        "capacity": ("New storage capacity", "units", 100.0, 10_000_000.0, True),
        "multiplier": ("Capacity change factor", "multiplier", 0.1, 10.0, True),
    },
    "set_warehouse_operating_cost": {
        "operating_cost": ("New operating cost", "currency_per_month", 0.0, 1e9, True),
        "multiplier": ("Operating cost change factor", "multiplier", 0.1, 10.0, True),
    },
    "add_vehicles": {
        "count": ("Vehicles added", "count", 1.0, 1000.0, True),
        "capacity": ("Capacity per new vehicle", "units", 1.0, 1_000_000.0, True),
        "operating_cost": ("Running cost per km", "currency_per_km", 0.0, 100_000.0, True),
        "speed": ("Effective average speed", "kmh", 1.0, 200.0, False),
        "fixed_daily_cost": ("Fixed cost per vehicle per day", "currency_per_day", 0.0, 1e6, True),
    },
    "remove_vehicles": {
        "count": ("Vehicles removed", "count", 1.0, 1000.0, True),
    },
    "set_vehicle_capacity": {
        "capacity": ("Capacity per vehicle", "units", 1.0, 1_000_000.0, True),
        "multiplier": ("Vehicle capacity factor", "multiplier", 0.1, 10.0, True),
    },
    "scale_demand": {
        "multiplier": ("Demand change factor", "multiplier", 0.1, 10.0, True),
    },
    "set_fuel_price": {
        "multiplier": ("Fuel price factor", "multiplier", 0.1, 10.0, True),
    },
    "set_delivery_cost": {
        "multiplier": ("Delivery cost factor", "multiplier", 0.1, 10.0, True),
    },
}

# Mutually exclusive pairs inside one change: setting one clears the other.
_EXCLUSIVE = {
    "set_warehouse_capacity": ("capacity", "multiplier"),
    "set_warehouse_operating_cost": ("operating_cost", "multiplier"),
    "set_vehicle_capacity": ("capacity", "multiplier"),
}


def _fmt(value: Any, unit: str) -> str:
    if not isinstance(value, (int, float)):
        return str(value)
    if unit == "multiplier":
        return f"x{float(value):.2f}"
    if unit == "ratio":
        return f"{float(value) * 100:.0f}%"
    if unit in ("count",):
        return f"{float(value):,.0f}"
    if unit == "kmh":
        return f"{float(value):.0f} km/h"
    if unit == "hours":
        return f"{float(value):.0f} h"
    if unit == "units":
        return f"{float(value):,.0f} units"
    if unit == "days":
        return f"{float(value):.1f} days"
    if unit == "percent":
        return f"{float(value) * 100:.1f}%"
    return f"{float(value):,.2f}"


def change_assumptions(changes: Iterable[dict[str, Any]]) -> list[Assumption]:
    """Turn the interpreted decision into editable, classified assumptions."""
    out: list[Assumption] = []
    for index, change in enumerate(changes):
        kind = str(change.get("type", ""))
        spec = _CHANGE_FIELDS.get(kind, {})
        assumed_fields = set(change.get("assumed_fields") or [])

        if kind == "add_warehouse":
            out.append(
                Assumption(
                    key=f"change.{index}.location",
                    label="New site location",
                    value=change.get("name", ""),
                    unit="text",
                    classification=KNOWN,
                    source="named in your request; coordinates from the built-in location list",
                    note=(
                        f"Placed at {change.get('latitude'):.4f}, {change.get('longitude'):.4f}. "
                        "Foresight never guesses coordinates."
                    ),
                    display=str(change.get("name", "")),
                )
            )

        for field_name, (label, unit, lo, hi, sweepable) in spec.items():
            value = change.get(field_name)
            if value is None:
                continue
            is_assumed = field_name in assumed_fields
            out.append(
                Assumption(
                    key=f"change.{index}.{field_name}",
                    label=label,
                    value=value,
                    unit=unit,
                    classification=ASSUMED if is_assumed else KNOWN,
                    source=(
                        "engine default - you did not state it"
                        if is_assumed
                        else "stated in your request"
                    ),
                    note=(
                        "Not stated in your request, so a typical figure was used. "
                        "Check it before you rely on the result."
                        if is_assumed
                        else ""
                    ),
                    editable=True,
                    sweepable=sweepable,
                    target={"kind": "change", "index": index, "field": field_name},
                    minimum=lo,
                    maximum=hi,
                    display=_fmt(value, unit),
                )
            )
    return out


# ---------------------------------------------------------------------------
# Current-state assumptions (measured from the business's own data)
# ---------------------------------------------------------------------------


def state_assumptions(
    warehouses: list[Warehouse],
    customers: list[Customer],
    vehicles: list[Vehicle],
    changes: Iterable[dict[str, Any]] = (),
) -> list[Assumption]:
    out: list[Assumption] = []
    total_demand = float(sum(c.daily_demand for c in customers))
    total_capacity = float(sum(w.capacity for w in warehouses if w.is_active))

    out.append(
        Assumption(
            key="state.daily_demand",
            label="Current daily demand",
            value=round(total_demand, 1),
            unit="units",
            classification=KNOWN,
            source=f"sum of {len(customers):,} customer records in your data",
            display=_fmt(total_demand, "units"),
        )
    )
    out.append(
        Assumption(
            key="state.total_capacity",
            label="Current total storage capacity",
            value=round(total_capacity, 1),
            unit="units",
            classification=KNOWN,
            source=f"{len([w for w in warehouses if w.is_active])} active site(s) in your data",
            display=_fmt(total_capacity, "units"),
        )
    )
    out.append(
        Assumption(
            key="state.fleet_size",
            label="Current fleet size",
            value=len(vehicles),
            unit="count",
            classification=KNOWN,
            source="vehicle records in your data",
            display=f"{len(vehicles)} vehicles",
        )
    )

    if warehouses and customers:
        c_lat = np.array([c.latitude for c in customers])
        c_lon = np.array([c.longitude for c in customers])
        dem = np.array([c.daily_demand for c in customers])
        best = np.full(c_lat.size, np.inf)
        for w in warehouses:
            if not w.is_active:
                continue
            d = road_distance_km(w.latitude, w.longitude, c_lat, c_lon)
            best = np.minimum(best, np.asarray(d))
        if np.isfinite(best).all() and dem.sum() > 0:
            weighted = float((best * dem).sum() / dem.sum())
            out.append(
                Assumption(
                    key="state.mean_distance_km",
                    label="Demand-weighted distance to the nearest site",
                    value=round(weighted, 1),
                    unit="km",
                    classification=ESTIMATED,
                    source=(
                        "computed from your customer and site coordinates "
                        "(great-circle x 1.35 road detour factor)"
                    ),
                    display=f"{weighted:,.1f} km",
                )
            )

    # Catchment demand around a proposed new site: a real, checkable derivation.
    for index, change in enumerate(changes):
        if change.get("type") != "add_warehouse" or not customers:
            continue
        lat, lon = change.get("latitude"), change.get("longitude")
        if lat is None or lon is None:
            continue
        d = np.asarray(
            road_distance_km(
                float(lat),
                float(lon),
                np.array([c.latitude for c in customers]),
                np.array([c.longitude for c in customers]),
            )
        )
        dem = np.array([c.daily_demand for c in customers])
        near = d <= CATCHMENT_KM
        catchment = float(dem[near].sum())
        share = catchment / float(dem.sum()) if dem.sum() > 0 else 0.0
        out.append(
            Assumption(
                key=f"state.catchment.{index}",
                label=f"Demand within {CATCHMENT_KM:.0f} km of {change.get('name', 'the new site')}",
                value=round(catchment, 1),
                unit="units",
                classification=ESTIMATED,
                source=(
                    f"{int(near.sum())} of your customers lie within {CATCHMENT_KM:.0f} km "
                    f"of that location ({share * 100:.0f}% of daily demand)"
                ),
                note=(
                    "This is what the new site could realistically serve at short range. "
                    "The simulation assigns customers by distance and capacity, so the "
                    "actual split is computed, not fixed here."
                ),
                display=_fmt(catchment, "units"),
            )
        )

    return out


# ---------------------------------------------------------------------------
# Economics + declared uncertainty
# ---------------------------------------------------------------------------


def economics_assumptions(business: Business | None) -> list[Assumption]:
    out: list[Assumption] = []
    econ = economics_of(business)
    for f in ECONOMIC_FIELDS:
        info = econ[f.key]
        supplied = bool(info["supplied_by_business"])
        out.append(
            Assumption(
                key=f"economics.{f.key}",
                label=f.label,
                value=info["value"],
                unit=f.unit,
                classification=KNOWN if supplied else ASSUMED,
                source=(
                    "set on your business profile" if supplied else "documented engine default"
                ),
                note=f.note
                + (
                    ""
                    if supplied
                    else " You have not supplied this, so a default is in force - it is one of the "
                    "first things to correct."
                ),
                editable=True,
                sweepable=f.material,
                target={"kind": "economics", "field": f.key},
                minimum=f.minimum,
                maximum=f.maximum,
                display=_fmt(info["value"], f.unit),
            )
        )
    return out


def uncertainty_assumptions() -> list[Assumption]:
    """Things that cannot be known - disclosed as modelled distributions."""
    p = DEFAULT_PARAMS
    return [
        Assumption(
            key="uncertainty.demand_regime",
            label="How far demand could drift from today's level",
            value=p.demand_level_sd,
            unit="percent",
            classification=UNKNOWN,
            source="not estimable from a single snapshot of your data",
            note=(
                f"Each simulated year draws its own demand level from a normal distribution "
                f"with a {p.demand_level_sd * 100:.0f}% standard deviation, clipped to "
                f"{p.demand_level_min:.2f}x-{p.demand_level_max:.2f}x, plus a "
                f"{p.demand_cv * 100:.0f}% day-to-day coefficient of variation per customer."
            ),
            display=f"±{p.demand_level_sd * 100:.0f}% per year",
        ),
        Assumption(
            key="uncertainty.fuel",
            label="Future fuel price volatility",
            value=p.fuel_sd,
            unit="percent",
            classification=UNKNOWN,
            source="external market factor",
            note=(
                f"Modelled as a {p.fuel_sd * 100:.0f}% standard deviation around today's cost, "
                f"clipped to {p.fuel_min:.1f}x-{p.fuel_max:.1f}x."
            ),
            display=f"±{p.fuel_sd * 100:.0f}%",
        ),
        Assumption(
            key="uncertainty.supply",
            label="Supplier disruption and lead time",
            value=p.disruption_prob,
            unit="percent",
            classification=UNKNOWN,
            source="supplier behaviour is not in your dataset",
            note=(
                f"{p.disruption_prob * 100:.0f}% of simulated years contain a supply disruption "
                f"lasting {p.disruption_min_days}-{p.disruption_max_days} days. Replenishment "
                f"lead time averages {p.lead_time_mean:.0f} days "
                f"(sd {p.lead_time_sd:.1f}, plus a per-year supplier reliability offset)."
            ),
            display=f"{p.disruption_prob * 100:.0f}% of years",
        ),
        Assumption(
            key="uncertainty.traffic",
            label="Road speed / traffic variability",
            value=p.traffic_sd,
            unit="percent",
            classification=UNKNOWN,
            source="not in your dataset",
            note=(
                f"Travel times vary by a {p.traffic_sd * 100:.0f}% standard deviation across "
                f"years and {p.traffic_daily_sigma * 100:.0f}% day to day."
            ),
            display=f"±{p.traffic_sd * 100:.0f}%",
        ),
    ]


def build_assumptions(
    business: Business | None,
    warehouses: list[Warehouse],
    customers: list[Customer],
    vehicles: list[Vehicle],
    changes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The full assumption set behind one decision, ready for review."""
    items = (
        change_assumptions(changes)
        + state_assumptions(warehouses, customers, vehicles, changes)
        + economics_assumptions(business)
        + uncertainty_assumptions()
    )
    return [a.to_dict() for a in items]


def summarise_classes(assumptions: list[dict[str, Any]]) -> dict[str, int]:
    counts = {KNOWN: 0, ESTIMATED: 0, ASSUMED: 0, UNKNOWN: 0}
    for a in assumptions:
        c = a.get("classification")
        if c in counts:
            counts[c] += 1
    return counts


# ---------------------------------------------------------------------------
# Applying edits
# ---------------------------------------------------------------------------


def apply_assumption_edits(
    changes: list[dict[str, Any]], assumptions: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Write edited assumption values back into the decision.

    Returns (changes, economics_overrides).  The changes are re-validated by the
    caller through the typed schema, so an out-of-range edit is rejected instead
    of silently reaching the engine.
    """
    edited = copy.deepcopy(changes)
    economics: dict[str, float] = {}

    for item in assumptions:
        target = item.get("target") or {}
        value = item.get("value")
        kind = target.get("kind")

        if kind == "economics":
            if isinstance(value, (int, float)):
                economics[str(target.get("field"))] = float(value)
            continue

        if kind != "change":
            continue

        index = target.get("index")
        field_name = target.get("field")
        if not isinstance(index, int) or index < 0 or index >= len(edited):
            raise ValueError(f"Assumption {item.get('key')!r} points at a change that no longer exists.")
        change = edited[index]
        if field_name not in change and field_name not in _CHANGE_FIELDS.get(
            str(change.get("type")), {}
        ):
            raise ValueError(
                f"Assumption {item.get('key')!r} points at unknown field {field_name!r}."
            )
        if field_name == "count":
            change[field_name] = int(round(float(value)))
        else:
            change[field_name] = float(value) if isinstance(value, (int, float)) else value

        pair = _EXCLUSIVE.get(str(change.get("type")))
        if pair and field_name in pair:
            other = pair[0] if pair[1] == field_name else pair[1]
            change[other] = None

    return edited, economics

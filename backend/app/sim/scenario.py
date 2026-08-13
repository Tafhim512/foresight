"""Turn database rows + a scenario's change list into a NetworkSpec.

This is the bridge between stored business data and the simulation engine, and
the only place scenario changes are applied.
"""

from __future__ import annotations

from typing import Any, Iterable

from pydantic import TypeAdapter, ValidationError

from app.models import Business, Customer, Vehicle, Warehouse
from app.schemas.changes import ScenarioChange
from app.sim.types import CustomerSpec, NetworkSpec, VehicleSpec, WarehouseSpec

_change_adapter: TypeAdapter[ScenarioChange] = TypeAdapter(ScenarioChange)


def parse_changes(raw: Iterable[dict[str, Any]]) -> list[Any]:
    """Validate stored change dicts back into typed models.

    Anything that does not validate is rejected loudly rather than silently
    skipped -- a malformed change must never quietly alter a simulation.
    """
    out = []
    for item in raw:
        try:
            out.append(_change_adapter.validate_python(item))
        except ValidationError as exc:
            raise ValueError(f"Invalid scenario change {item!r}: {exc}") from exc
    return out


def base_spec(
    business: Business,
    warehouses: list[Warehouse],
    customers: list[Customer],
    vehicles: list[Vehicle],
) -> NetworkSpec:
    return NetworkSpec(
        warehouses=tuple(
            WarehouseSpec(
                name=w.name,
                latitude=w.latitude,
                longitude=w.longitude,
                capacity=w.capacity,
                operating_cost=w.operating_cost,
                initial_inventory=w.current_inventory,
            )
            for w in warehouses
            if w.is_active
        ),
        customers=tuple(
            CustomerSpec(
                name=c.name,
                latitude=c.latitude,
                longitude=c.longitude,
                daily_demand=c.daily_demand,
                priority=c.priority,
            )
            for c in customers
        ),
        vehicles=tuple(
            VehicleSpec(
                name=v.name,
                capacity=v.capacity,
                operating_cost=v.operating_cost,
                speed=v.speed,
                fixed_daily_cost=v.fixed_daily_cost,
            )
            for v in vehicles
        ),
    )


def _match_warehouse(names: list[str], query: str) -> int | None:
    """Case-insensitive, substring-tolerant warehouse lookup."""
    q = query.strip().lower()
    for i, n in enumerate(names):
        if n.lower() == q:
            return i
    for i, n in enumerate(names):
        if q in n.lower() or n.lower() in q:
            return i
    return None


def apply_changes(spec: NetworkSpec, changes: Iterable[Any]) -> NetworkSpec:
    """Apply a validated change list to a network, returning a new spec."""
    warehouses = list(spec.warehouses)
    vehicles = list(spec.vehicles)
    demand_mult = spec.demand_multiplier
    fuel_mult = spec.fuel_multiplier
    delivery_mult = spec.delivery_cost_multiplier

    for ch in changes:
        kind = ch.type

        if kind == "add_warehouse":
            warehouses.append(
                WarehouseSpec(
                    name=ch.name,
                    latitude=ch.latitude,
                    longitude=ch.longitude,
                    capacity=ch.capacity,
                    operating_cost=ch.operating_cost,
                    initial_inventory=ch.capacity * ch.initial_inventory_ratio,
                )
            )

        elif kind == "remove_warehouse":
            names = [w.name for w in warehouses]
            i = _match_warehouse(names, ch.warehouse_name)
            if i is None:
                raise ValueError(f"No warehouse matching {ch.warehouse_name!r} to remove.")
            if len(warehouses) <= 1:
                raise ValueError("Cannot remove the last remaining warehouse.")
            warehouses.pop(i)

        elif kind == "set_warehouse_capacity":
            names = [w.name for w in warehouses]
            i = _match_warehouse(names, ch.warehouse_name)
            if i is None:
                raise ValueError(f"No warehouse matching {ch.warehouse_name!r}.")
            w = warehouses[i]
            new_cap = ch.capacity if ch.capacity is not None else w.capacity * (ch.multiplier or 1.0)
            warehouses[i] = WarehouseSpec(
                name=w.name,
                latitude=w.latitude,
                longitude=w.longitude,
                capacity=max(new_cap, 1.0),
                operating_cost=w.operating_cost,
                initial_inventory=min(w.initial_inventory, max(new_cap, 1.0)),
            )

        elif kind == "set_warehouse_operating_cost":
            names = [w.name for w in warehouses]
            i = _match_warehouse(names, ch.warehouse_name)
            if i is None:
                raise ValueError(f"No warehouse matching {ch.warehouse_name!r}.")
            w = warehouses[i]
            new_cost = (
                ch.operating_cost
                if ch.operating_cost is not None
                else w.operating_cost * (ch.multiplier or 1.0)
            )
            warehouses[i] = WarehouseSpec(
                name=w.name,
                latitude=w.latitude,
                longitude=w.longitude,
                capacity=w.capacity,
                operating_cost=max(new_cost, 0.0),
                initial_inventory=w.initial_inventory,
            )

        elif kind == "add_vehicles":
            start = len(vehicles) + 1
            for k in range(ch.count):
                vehicles.append(
                    VehicleSpec(
                        name=f"{ch.name_prefix} {start + k}",
                        capacity=ch.capacity,
                        operating_cost=ch.operating_cost,
                        speed=ch.speed,
                        fixed_daily_cost=ch.fixed_daily_cost,
                    )
                )

        elif kind == "remove_vehicles":
            n = min(ch.count, max(len(vehicles) - 1, 0))
            if n <= 0:
                raise ValueError("Cannot remove vehicles: the fleet would be empty.")
            # Remove the least efficient (highest cost per unit carried) first.
            order = sorted(
                range(len(vehicles)),
                key=lambda i: -(vehicles[i].operating_cost / max(vehicles[i].capacity, 1.0)),
            )
            for i in sorted(order[:n], reverse=True):
                vehicles.pop(i)

        elif kind == "set_vehicle_capacity":
            vehicles = [
                VehicleSpec(
                    name=v.name,
                    capacity=(
                        ch.capacity if ch.capacity is not None else v.capacity * (ch.multiplier or 1.0)
                    ),
                    operating_cost=v.operating_cost,
                    speed=v.speed,
                    fixed_daily_cost=v.fixed_daily_cost,
                )
                for v in vehicles
            ]

        elif kind == "scale_demand":
            demand_mult *= ch.multiplier

        elif kind == "set_fuel_price":
            fuel_mult *= ch.multiplier

        elif kind == "set_delivery_cost":
            delivery_mult *= ch.multiplier

        else:  # pragma: no cover - the discriminated union prevents this
            raise ValueError(f"Unsupported change type: {kind}")

    if not warehouses:
        raise ValueError("The resulting network has no warehouses.")

    return NetworkSpec(
        warehouses=tuple(warehouses),
        customers=spec.customers,
        vehicles=tuple(vehicles),
        demand_multiplier=demand_mult,
        fuel_multiplier=fuel_mult,
        delivery_cost_multiplier=delivery_mult,
    )


def describe_changes(changes: Iterable[Any]) -> list[str]:
    """Human-readable one-liners for the UI."""
    out: list[str] = []
    for ch in changes:
        t = ch.type
        if t == "add_warehouse":
            out.append(
                f"Add warehouse '{ch.name}' at ({ch.latitude:.4f}, {ch.longitude:.4f}) "
                f"with {ch.capacity:,.0f} units capacity"
            )
        elif t == "remove_warehouse":
            out.append(f"Close warehouse '{ch.warehouse_name}'")
        elif t == "set_warehouse_capacity":
            v = f"{ch.capacity:,.0f} units" if ch.capacity is not None else f"x{ch.multiplier:.2f}"
            out.append(f"Set '{ch.warehouse_name}' capacity to {v}")
        elif t == "set_warehouse_operating_cost":
            v = (
                f"{ch.operating_cost:,.0f}/month"
                if ch.operating_cost is not None
                else f"x{ch.multiplier:.2f}"
            )
            out.append(f"Set '{ch.warehouse_name}' operating cost to {v}")
        elif t == "add_vehicles":
            out.append(f"Add {ch.count} vehicles of {ch.capacity:,.0f} units capacity")
        elif t == "remove_vehicles":
            out.append(f"Remove {ch.count} vehicles")
        elif t == "set_vehicle_capacity":
            v = f"{ch.capacity:,.0f}" if ch.capacity is not None else f"x{ch.multiplier:.2f}"
            out.append(f"Set vehicle capacity to {v}")
        elif t == "scale_demand":
            out.append(f"Scale demand by x{ch.multiplier:.2f}")
        elif t == "set_fuel_price":
            out.append(f"Scale fuel price by x{ch.multiplier:.2f}")
        elif t == "set_delivery_cost":
            out.append(f"Scale delivery cost by x{ch.multiplier:.2f}")
    return out

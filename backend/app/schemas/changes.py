"""The scenario change DSL.

Every change is a discriminated union member with hard bounds.  This is the
ONLY vocabulary the natural-language interpreter (and the LLM) is allowed to
emit, which is what makes untrusted text safe to act on: anything that does not
validate against these models is rejected outright.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

Latitude = Annotated[float, Field(ge=-90.0, le=90.0)]
Longitude = Annotated[float, Field(ge=-180.0, le=180.0)]
Capacity = Annotated[float, Field(gt=0.0, le=10_000_000.0)]
Money = Annotated[float, Field(ge=0.0, le=1_000_000_000.0)]
Multiplier = Annotated[float, Field(gt=0.0, le=10.0)]


class _ChangeBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Fields the interpreter filled with a default rather than reading from the
    # user's text.  The UI flags these so the user knows what to check.
    assumed_fields: list[str] = Field(default_factory=list)


class AddWarehouse(_ChangeBase):
    type: Literal["add_warehouse"] = "add_warehouse"
    name: str = Field(min_length=1, max_length=200)
    latitude: Latitude
    longitude: Longitude
    capacity: Capacity = 20_000.0
    operating_cost: Money = 300_000.0  # per month
    initial_inventory_ratio: float = Field(default=0.6, ge=0.0, le=1.0)


class RemoveWarehouse(_ChangeBase):
    type: Literal["remove_warehouse"] = "remove_warehouse"
    warehouse_name: str = Field(min_length=1, max_length=200)


class SetWarehouseCapacity(_ChangeBase):
    type: Literal["set_warehouse_capacity"] = "set_warehouse_capacity"
    warehouse_name: str = Field(min_length=1, max_length=200)
    capacity: Capacity | None = None
    multiplier: Multiplier | None = None


class SetWarehouseOperatingCost(_ChangeBase):
    type: Literal["set_warehouse_operating_cost"] = "set_warehouse_operating_cost"
    warehouse_name: str = Field(min_length=1, max_length=200)
    operating_cost: Money | None = None
    multiplier: Multiplier | None = None


class AddVehicles(_ChangeBase):
    type: Literal["add_vehicles"] = "add_vehicles"
    count: int = Field(ge=1, le=1000)
    capacity: Capacity = 700.0
    operating_cost: Money = 24.0  # per km
    speed: float = Field(default=38.0, gt=0.0, le=200.0)
    fixed_daily_cost: Money = 2_500.0
    name_prefix: str = Field(default="New Vehicle", min_length=1, max_length=80)


class RemoveVehicles(_ChangeBase):
    type: Literal["remove_vehicles"] = "remove_vehicles"
    count: int = Field(ge=1, le=1000)


class SetVehicleCapacity(_ChangeBase):
    type: Literal["set_vehicle_capacity"] = "set_vehicle_capacity"
    multiplier: Multiplier | None = None
    capacity: Capacity | None = None


class ScaleDemand(_ChangeBase):
    type: Literal["scale_demand"] = "scale_demand"
    multiplier: Multiplier


class SetFuelPrice(_ChangeBase):
    type: Literal["set_fuel_price"] = "set_fuel_price"
    multiplier: Multiplier


class SetDeliveryCost(_ChangeBase):
    type: Literal["set_delivery_cost"] = "set_delivery_cost"
    multiplier: Multiplier


ScenarioChange = Annotated[
    Union[
        AddWarehouse,
        RemoveWarehouse,
        SetWarehouseCapacity,
        SetWarehouseOperatingCost,
        AddVehicles,
        RemoveVehicles,
        SetVehicleCapacity,
        ScaleDemand,
        SetFuelPrice,
        SetDeliveryCost,
    ],
    Field(discriminator="type"),
]


CHANGE_LABELS: dict[str, str] = {
    "add_warehouse": "Add Warehouse",
    "remove_warehouse": "Close Warehouse",
    "set_warehouse_capacity": "Change Warehouse Capacity",
    "set_warehouse_operating_cost": "Change Warehouse Operating Cost",
    "add_vehicles": "Add Vehicles",
    "remove_vehicles": "Remove Vehicles",
    "set_vehicle_capacity": "Change Vehicle Capacity",
    "scale_demand": "Change Demand",
    "set_fuel_price": "Change Fuel Price",
    "set_delivery_cost": "Change Delivery Cost",
}

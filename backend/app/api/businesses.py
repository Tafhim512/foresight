"""Business, warehouse, customer, vehicle and demo endpoints."""

from __future__ import annotations

import csv
import io
import math
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Business, Customer, Scenario, Vehicle, Warehouse
from app.schemas import (
    BusinessCreate,
    BusinessOut,
    BusinessSummary,
    CustomerCreate,
    CustomerOut,
    CustomerUpdate,
    NetworkOut,
    VehicleCreate,
    VehicleOut,
    VehicleUpdate,
    WarehouseCreate,
    WarehouseOut,
    WarehouseUpdate,
)
from app.seed.demo import seed_demo
from app.sim.types import DEFAULT_PARAMS

router = APIRouter(prefix="/api", tags=["business"])

UNITS_PER_ORDER = DEFAULT_PARAMS.units_per_order


def _get_business(db: Session, business_id: str) -> Business:
    biz = db.get(Business, business_id)
    if biz is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return biz


def _summarise(db: Session, biz: Business) -> BusinessSummary:
    warehouses = db.query(Warehouse).filter(Warehouse.business_id == biz.id).count()
    vehicles = db.query(Vehicle).filter(Vehicle.business_id == biz.id).count()
    customers = db.query(Customer).filter(Customer.business_id == biz.id).all()
    demand = sum(c.daily_demand for c in customers)
    return BusinessSummary(
        id=biz.id,
        name=biz.name,
        currency=biz.currency,
        is_demo=biz.is_demo,
        created_at=biz.created_at,
        warehouse_count=warehouses,
        customer_count=len(customers),
        vehicle_count=vehicles,
        daily_orders=int(round(demand / UNITS_PER_ORDER)),
        daily_demand_units=round(demand, 1),
    )


# ---------------------------------------------------------------------------
# Businesses
# ---------------------------------------------------------------------------


@router.get("/businesses", response_model=list[BusinessSummary])
def list_businesses(db: Session = Depends(get_db)) -> list[BusinessSummary]:
    """All businesses in this workspace, with headline counts."""
    return [_summarise(db, b) for b in db.query(Business).order_by(Business.created_at).all()]


@router.post("/businesses", response_model=BusinessOut, status_code=201)
def create_business(payload: BusinessCreate, db: Session = Depends(get_db)) -> Business:
    biz = Business(name=payload.name, currency=payload.currency, is_demo=False)
    db.add(biz)
    db.flush()
    db.add(
        Scenario(
            business_id=biz.id,
            name="Current Network",
            description="The network as it operates today.",
            base_configuration={},
            changes=[],
            is_baseline=True,
        )
    )
    db.commit()
    db.refresh(biz)
    return biz


@router.get("/businesses/{business_id}", response_model=BusinessSummary)
def get_business(business_id: str, db: Session = Depends(get_db)) -> BusinessSummary:
    return _summarise(db, _get_business(db, business_id))


@router.delete("/businesses/{business_id}", status_code=204, response_class=Response)
def delete_business(business_id: str, db: Session = Depends(get_db)):
    biz = _get_business(db, business_id)
    db.delete(biz)
    db.commit()


@router.get("/businesses/{business_id}/network", response_model=NetworkOut)
def get_network(business_id: str, db: Session = Depends(get_db)) -> NetworkOut:
    """The full current network: every warehouse, customer and vehicle."""
    biz = _get_business(db, business_id)
    return NetworkOut(
        business=BusinessOut.model_validate(biz),
        warehouses=[
            WarehouseOut.model_validate(w)
            for w in db.query(Warehouse).filter(Warehouse.business_id == biz.id).all()
        ],
        customers=[
            CustomerOut.model_validate(c)
            for c in db.query(Customer).filter(Customer.business_id == biz.id).all()
        ],
        vehicles=[
            VehicleOut.model_validate(v)
            for v in db.query(Vehicle).filter(Vehicle.business_id == biz.id).all()
        ],
    )


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------


@router.post("/demo/reset", response_model=BusinessSummary)
def reset_demo(db: Session = Depends(get_db)) -> BusinessSummary:
    """Create or recreate the Nova Distribution demo business.

    The data is fictional and is always flagged as demo data.
    """
    biz = seed_demo(db, force=True)
    return _summarise(db, biz)


@router.get("/demo", response_model=BusinessSummary | None)
def get_demo(db: Session = Depends(get_db)) -> BusinessSummary | None:
    biz = db.query(Business).filter(Business.is_demo.is_(True)).first()
    return _summarise(db, biz) if biz else None


# ---------------------------------------------------------------------------
# Warehouses
# ---------------------------------------------------------------------------


@router.post("/businesses/{business_id}/warehouses", response_model=WarehouseOut, status_code=201)
def create_warehouse(
    business_id: str, payload: WarehouseCreate, db: Session = Depends(get_db)
) -> Warehouse:
    _get_business(db, business_id)
    wh = Warehouse(business_id=business_id, **payload.model_dump())
    db.add(wh)
    db.commit()
    db.refresh(wh)
    return wh


@router.patch("/warehouses/{warehouse_id}", response_model=WarehouseOut)
def update_warehouse(
    warehouse_id: str, payload: WarehouseUpdate, db: Session = Depends(get_db)
) -> Warehouse:
    wh = db.get(Warehouse, warehouse_id)
    if wh is None:
        raise HTTPException(status_code=404, detail="Warehouse not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(wh, k, v)
    db.commit()
    db.refresh(wh)
    return wh


@router.delete("/warehouses/{warehouse_id}", status_code=204, response_class=Response)
def delete_warehouse(warehouse_id: str, db: Session = Depends(get_db)):
    wh = db.get(Warehouse, warehouse_id)
    if wh is None:
        raise HTTPException(status_code=404, detail="Warehouse not found")
    remaining = (
        db.query(Warehouse).filter(Warehouse.business_id == wh.business_id).count()
    )
    if remaining <= 1:
        raise HTTPException(
            status_code=400, detail="Cannot delete the last warehouse in a network."
        )
    db.delete(wh)
    db.commit()


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------


@router.get("/businesses/{business_id}/customers", response_model=list[CustomerOut])
def list_customers(
    business_id: str,
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[Customer]:
    _get_business(db, business_id)
    return (
        db.query(Customer)
        .filter(Customer.business_id == business_id)
        .order_by(Customer.name)
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.post("/businesses/{business_id}/customers", response_model=CustomerOut, status_code=201)
def create_customer(
    business_id: str, payload: CustomerCreate, db: Session = Depends(get_db)
) -> Customer:
    _get_business(db, business_id)
    c = Customer(business_id=business_id, **payload.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.patch("/customers/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: str, payload: CustomerUpdate, db: Session = Depends(get_db)
) -> Customer:
    c = db.get(Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return c


@router.delete("/customers/{customer_id}", status_code=204, response_class=Response)
def delete_customer(customer_id: str, db: Session = Depends(get_db)):
    c = db.get(Customer, customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    db.delete(c)
    db.commit()


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------


@router.post("/businesses/{business_id}/vehicles", response_model=VehicleOut, status_code=201)
def create_vehicle(
    business_id: str, payload: VehicleCreate, db: Session = Depends(get_db)
) -> Vehicle:
    _get_business(db, business_id)
    v = Vehicle(business_id=business_id, **payload.model_dump())
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(
    vehicle_id: str, payload: VehicleUpdate, db: Session = Depends(get_db)
) -> Vehicle:
    v = db.get(Vehicle, vehicle_id)
    if v is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    for k, val in payload.model_dump(exclude_unset=True).items():
        setattr(v, k, val)
    db.commit()
    db.refresh(v)
    return v


@router.delete("/vehicles/{vehicle_id}", status_code=204, response_class=Response)
def delete_vehicle(vehicle_id: str, db: Session = Depends(get_db)):
    v = db.get(Vehicle, vehicle_id)
    if v is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    db.delete(v)
    db.commit()


# ---------------------------------------------------------------------------
# CSV import
# ---------------------------------------------------------------------------

CUSTOMER_COLUMNS = {"name", "latitude", "longitude", "daily_demand", "priority", "region"}
REQUIRED_CUSTOMER_COLUMNS = {"name", "latitude", "longitude", "daily_demand"}


@router.post("/businesses/{business_id}/customers/import")
async def import_customers_csv(
    business_id: str,
    file: UploadFile = File(...),
    replace: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Import customers from a CSV file.

    Parsed with the standard-library CSV reader against a strict column
    allowlist.  Uploaded content is never executed, never deserialised as code
    and never evaluated; every row is validated and the whole import is
    rejected if any row fails.
    """
    _get_business(db, business_id)

    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_bytes // 1024 // 1024} MB limit.",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="File is empty.")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded.") from None

    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    if not REQUIRED_CUSTOMER_COLUMNS.issubset(headers):
        missing = sorted(REQUIRED_CUSTOMER_COLUMNS - headers)
        raise HTTPException(status_code=400, detail=f"Missing required columns: {missing}")
    unknown = sorted(headers - CUSTOMER_COLUMNS)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unsupported columns: {unknown}")

    parsed: list[CustomerCreate] = []
    errors: list[dict[str, Any]] = []

    for line_no, row in enumerate(reader, start=2):
        if len(parsed) >= settings.max_csv_rows:
            errors.append(
                {"row": line_no, "error": f"Row limit of {settings.max_csv_rows} exceeded."}
            )
            break
        clean = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            parsed.append(
                CustomerCreate(
                    name=clean.get("name", ""),
                    latitude=float(clean["latitude"]),
                    longitude=float(clean["longitude"]),
                    daily_demand=float(clean["daily_demand"]),
                    priority=int(clean["priority"]) if clean.get("priority") else 2,
                    region=clean.get("region") or None,
                )
            )
        except (ValidationError, ValueError, KeyError) as exc:
            errors.append({"row": line_no, "error": str(exc)[:300]})

    if errors:
        # All-or-nothing: never leave a half-imported dataset behind.
        raise HTTPException(
            status_code=422,
            detail={"message": "Import rejected; no rows were written.", "errors": errors[:50]},
        )
    if not parsed:
        raise HTTPException(status_code=400, detail="No data rows found.")

    if replace:
        db.query(Customer).filter(Customer.business_id == business_id).delete()
    for p in parsed:
        db.add(Customer(business_id=business_id, **p.model_dump()))
    db.commit()

    return {"imported": len(parsed), "replaced": replace}


# ---------------------------------------------------------------------------
# Generic CSV import for warehouses and vehicles
# ---------------------------------------------------------------------------

WAREHOUSE_COLUMNS = {"name", "latitude", "longitude", "capacity", "operating_cost", "current_inventory"}
VEHICLE_COLUMNS = {"name", "capacity", "operating_cost", "speed", "fixed_daily_cost", "home_warehouse"}


def _parse_csv(
    raw: bytes,
    filename: str | None,
    columns: set[str],
    required: set[str],
    factory,
) -> tuple[list, list[dict]]:
    """Shared CSV ingest: strict allowlist, all-or-nothing, never executed."""
    if not (filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.max_upload_bytes // 1024 // 1024} MB limit.")
    if not raw:
        raise HTTPException(status_code=400, detail="File is empty.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded.")
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    if not required.issubset(headers):
        missing = sorted(required - headers)
        raise HTTPException(status_code=400, detail=f"Missing required columns: {missing}")
    unknown = sorted(headers - columns)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unsupported columns: {unknown}")
    parsed: list = []
    errors: list[dict] = []
    for line_no, row in enumerate(reader, start=2):
        if len(parsed) >= settings.max_csv_rows:
            errors.append({"row": line_no, "error": f"Row limit of {settings.max_csv_rows} exceeded."})
            break
        clean = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            parsed.append(factory(clean))
        except (ValidationError, ValueError, KeyError) as exc:
            errors.append({"row": line_no, "error": str(exc)[:300]})
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"message": "Import rejected; no rows were written.", "errors": errors[:50]},
        )
    if not parsed:
        raise HTTPException(status_code=400, detail="No data rows found.")
    return parsed, errors


@router.post("/businesses/{business_id}/warehouses/import")
async def import_warehouses_csv(
    business_id: str,
    file: UploadFile = File(...),
    replace: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Import warehouses from CSV against a strict column allowlist.

    Never executed, never evaluated; all-or-nothing on validation failure.
    """
    _get_business(db, business_id)
    raw = await file.read()
    parsed, _ = _parse_csv(
        raw, file.filename, WAREHOUSE_COLUMNS,
        {"name", "latitude", "longitude", "capacity"},
        lambda c: WarehouseCreate(
            name=c.get("name", ""),
            latitude=float(c["latitude"]),
            longitude=float(c["longitude"]),
            capacity=float(c["capacity"]),
            **({"operating_cost": float(c["operating_cost"])} if c.get("operating_cost") else {}),
            **({"current_inventory": float(c["current_inventory"])} if c.get("current_inventory") else {}),
        ),
    )
    if replace:
        db.query(Warehouse).filter(Warehouse.business_id == business_id).delete()
    for p in parsed:
        db.add(Warehouse(business_id=business_id, **p.model_dump()))
    db.commit()
    return {"imported": len(parsed), "replaced": replace}


@router.post("/businesses/{business_id}/vehicles/import")
async def import_vehicles_csv(
    business_id: str,
    file: UploadFile = File(...),
    replace: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Import vehicles from CSV against a strict column allowlist."""
    _get_business(db, business_id)
    raw = await file.read()
    parsed, _ = _parse_csv(
        raw, file.filename, VEHICLE_COLUMNS,
        {"name", "capacity", "operating_cost"},
        lambda c: VehicleCreate(
            name=c.get("name", ""),
            capacity=float(c["capacity"]),
            operating_cost=float(c["operating_cost"]),
            speed=float(c["speed"]) if c.get("speed") else 38.0,
            fixed_daily_cost=float(c["fixed_daily_cost"]) if c.get("fixed_daily_cost") else 2500.0,
        ),
    )
    if replace:
        db.query(Vehicle).filter(Vehicle.business_id == business_id).delete()
    for p in parsed:
        db.add(Vehicle(business_id=business_id, **p.model_dump()))
    db.commit()
    return {"imported": len(parsed), "replaced": replace}


@router.get("/businesses/{business_id}/readiness", response_model=dict)
def data_readiness(business_id: str, db: Session = Depends(get_db)) -> dict:
    """Data Readiness v2: a meaningful, auditable score for the model.

    Answers two questions before a serious simulation: how much of the model is
    the business's own data versus engine defaults, and are the structural pieces
    required to simulate even present?  Every component is returned so the UI can
    show exactly what to fix.
    """
    from app.decide.assumptions import build_assumptions
    from app.decide.readiness import assess_readiness

    biz = _get_business(db, business_id)
    warehouses = db.query(Warehouse).filter(Warehouse.business_id == business_id).all()
    customers = db.query(Customer).filter(Customer.business_id == business_id).all()
    vehicles = db.query(Vehicle).filter(Vehicle.business_id == business_id).all()

    assumptions = build_assumptions(biz, warehouses, customers, vehicles, [])
    return assess_readiness(biz, warehouses, customers, vehicles, assumptions)

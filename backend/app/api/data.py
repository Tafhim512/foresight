"""Resilient CSV import for real business data.

Real exports rarely use the exact column names the model wants, so a strict
header check rejects perfectly good data.  These endpoints normalise headers
(strip, lowercase, drop spaces/underscores) and match them against a synonym
table, so "Customer Name" -> name, "Demand" -> daily_demand, "Lat" -> latitude,
and so on.  If a required field still cannot be mapped, the import fails with a
precise, actionable message listing what is present and what is needed.

Uploaded bytes are never executed or evaluated; every row is validated and the
whole import is rejected if any row fails (all-or-nothing).
"""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Business, Customer, Vehicle, Warehouse
from app.schemas import CustomerCreate, VehicleCreate, WarehouseCreate

router = APIRouter(prefix="/api/data", tags=["data"])

SYNONYMS: dict[str, list[str]] = {
    "name": ["name", "customername", "customer", "warehousename", "warehouse", "sitename", "site", "store", "branch"],
    "latitude": ["latitude", "lat", "y", "ylat"],
    "longitude": ["longitude", "lon", "lng", "long", "x", "xlon"],
    "daily_demand": ["dailydemand", "demand", "demandunits", "unitsperday", "orders", "units"],
    "priority": ["priority", "tier", "class"],
    "region": ["region", "zone", "area", "territory"],
    "capacity": ["capacity", "cap", "storage", "storagesize"],
    "operating_cost": ["operatingcost", "opex", "rent", "monthlycost", "cost"],
    "current_inventory": ["currentinventory", "inventory", "stock", "onhand"],
    "speed": ["speed", "avgspeed", "velocity"],
    "fixed_daily_cost": ["fixeddailycost", "dailyfixed", "fixedcost", "fixed"],
    "home_warehouse": ["homewarehouse", "base", "depot"],
}

REQUIRED = {
    "customers": {"name", "latitude", "longitude", "daily_demand"},
    "warehouses": {"name", "latitude", "longitude", "capacity"},
    "vehicles": {"name", "capacity", "operating_cost"},
}

FACTORY = {
    "customers": CustomerCreate,
    "warehouses": WarehouseCreate,
    "vehicles": VehicleCreate,
}


def _normalise_header(h: str) -> str:
    return "".join(ch for ch in (h or "").strip().lower() if ch.isalnum())


def _resolve_columns(headers: list[str], kind: str) -> tuple[dict[str, str], set[str]]:
    """Return (canonical->raw_header mapping, missing required canonical set)."""
    norm_to_raw = {_normalise_header(h): h for h in headers}
    mapping: dict[str, str] = {}
    for canonical, syns in SYNONYMS.items():
        for syn in syns:
            if syn in norm_to_raw:
                mapping[canonical] = norm_to_raw[syn]
                break
    missing = {c for c in REQUIRED[kind] if c not in mapping}
    return mapping, missing


def _parse_flexible(
    raw: bytes,
    filename: str | None,
    kind: str,
) -> tuple[list[dict], list[dict[str, Any]]]:
    if not (filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the upload limit.")
    if not raw:
        raise HTTPException(status_code=400, detail="File is empty.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded.")

    reader = csv.DictReader(io.StringIO(text))
    headers = [h for h in (reader.fieldnames or [])]
    mapping, missing = _resolve_columns(headers, kind)
    if missing:
        present = sorted(_normalise_header(h) for h in headers)
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Could not map the required columns.",
                "missing_required": sorted(missing),
                "present_headers": present,
                "suggestion": "Rename columns to a known name (e.g. name, latitude, longitude, daily_demand).",
            },
        )

    factory = FACTORY[kind]
    parsed: list[dict] = []
    errors: list[dict[str, Any]] = []
    for line_no, row in enumerate(reader, start=2):
        if len(parsed) >= settings.max_csv_rows:
            errors.append({"row": line_no, "error": f"Row limit of {settings.max_csv_rows} exceeded."})
            break
        clean = {
            canonical: (row.get(raw_h) or "").strip()
            for canonical, raw_h in mapping.items()
            if (row.get(raw_h) or "").strip() != ""
        }
        try:
            obj = factory(**clean)
            parsed.append(obj.model_dump())
        except (ValidationError, ValueError) as exc:
            errors.append({"row": line_no, "error": str(exc)[:300]})

    if errors:
        raise HTTPException(
            status_code=422,
            detail={"message": "Import rejected; no rows were written.", "errors": errors[:50]},
        )
    if not parsed:
        raise HTTPException(status_code=400, detail="No data rows found.")
    return parsed, []


def _commit(kind: str, business_id: str, parsed: list[dict], replace: bool, db: Session) -> int:
    model = {"customers": Customer, "warehouses": Warehouse, "vehicles": Vehicle}[kind]
    if replace:
        db.query(model).filter(model.business_id == business_id).delete()
    for p in parsed:
        db.add(model(business_id=business_id, **p))
    db.commit()
    return len(parsed)


def _import_endpoint(kind: str, business_id: str, file: UploadFile, replace: bool, db: Session) -> dict:
    if db.get(Business, business_id) is None:
        raise HTTPException(status_code=404, detail="Business not found")
    raw = file.file.read()
    parsed, _ = _parse_flexible(raw, file.filename, kind)
    imported = _commit(kind, business_id, parsed, replace, db)
    return {"kind": kind, "imported": imported, "replaced": replace}


@router.post("/{business_id}/customers/import")
async def import_customers(
    business_id: str, file: UploadFile = File(...), replace: bool = Query(default=False), db: Session = Depends(get_db)
):
    return _import_endpoint("customers", business_id, file, replace, db)


@router.post("/{business_id}/warehouses/import")
async def import_warehouses(
    business_id: str, file: UploadFile = File(...), replace: bool = Query(default=False), db: Session = Depends(get_db)
):
    return _import_endpoint("warehouses", business_id, file, replace, db)


@router.post("/{business_id}/vehicles/import")
async def import_vehicles(
    business_id: str, file: UploadFile = File(...), replace: bool = Query(default=False), db: Session = Depends(get_db)
):
    return _import_endpoint("vehicles", business_id, file, replace, db)


@router.post("/{business_id}/{kind}/inspect")
async def inspect_csv(
    business_id: str, kind: str, file: UploadFile = File(...), db: Session = Depends(get_db)
):
    """Preview a CSV: which columns mapped, what is missing, and a sample row."""
    if kind not in REQUIRED:
        raise HTTPException(status_code=400, detail="Unknown entity kind.")
    raw = file.file.read()
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the upload limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded.")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h for h in (reader.fieldnames or [])]
    mapping, missing = _resolve_columns(headers, kind)
    sample = next(reader, None)
    return {
        "kind": kind,
        "present_headers": headers,
        "mapped": mapping,
        "missing_required": sorted(missing),
        "can_import": not missing,
        "sample_row": sample,
        "row_count_estimate": sum(1 for _ in reader) + (1 if sample else 0),
    }

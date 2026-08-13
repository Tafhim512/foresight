"""Nova Distribution - the built-in demo logistics business.

This is FICTIONAL data, generated deterministically from a fixed seed so the
demo is identical on every machine.  It is always flagged `is_demo=True` and
labelled "DEMO DATA" in the UI.  It is not, and never claims to be, real
customer data.

Geography note: the customer field deliberately includes a real northern
cluster (Gazipur / Tangail / Mymensingh) that is currently served at long range
from Dhaka.  That is what gives the flagship "open a warehouse in Gazipur"
question a genuine, physically-grounded answer rather than a rigged one.
"""

from __future__ import annotations

import numpy as np
from sqlalchemy.orm import Session

from app.models import Business, Customer, Scenario, Vehicle, Warehouse

DEMO_BUSINESS_NAME = "Nova Distribution"
DEMO_SEED = 20240517

# (name, lat, lon, share of customers, spread in degrees, demand scale)
#
# The northern corridor (Gazipur / Tangail / Mymensingh / Bogura) is ~34% of
# demand and sits 27-165 km from the nearest DC in Dhaka.  That is a genuine
# network-design weakness in the demo company, and it is what the flagship
# "open a warehouse in Gazipur" question is actually testing.
_CLUSTERS: list[tuple[str, float, float, float, float, float]] = [
    ("Dhaka Metro", 23.7808, 90.4074, 0.22, 0.075, 1.15),
    ("Narayanganj", 23.6238, 90.4990, 0.09, 0.055, 1.05),
    ("Gazipur Belt", 23.9999, 90.4203, 0.14, 0.085, 1.10),
    ("Tangail", 24.2513, 89.9167, 0.07, 0.075, 0.95),
    ("Mymensingh", 24.7471, 90.4203, 0.08, 0.080, 0.90),
    ("Bogura", 24.8465, 89.3773, 0.05, 0.070, 0.80),
    ("Chattogram", 22.3569, 91.7832, 0.14, 0.090, 1.05),
    ("Cumilla", 23.4607, 91.1809, 0.07, 0.070, 0.90),
    ("Sylhet", 24.8949, 91.8687, 0.05, 0.080, 0.75),
    ("Khulna", 22.8456, 89.5403, 0.05, 0.085, 0.80),
    ("Rajshahi", 24.3745, 88.6042, 0.04, 0.080, 0.75),
]

_WAREHOUSES: list[dict] = [
    {
        "name": "Dhaka - Tejgaon DC",
        "latitude": 23.7639,
        "longitude": 90.3889,
        "capacity": 38_000.0,
        "operating_cost": 660_000.0,
    },
    {
        "name": "Narayanganj DC",
        "latitude": 23.6238,
        "longitude": 90.4990,
        "capacity": 25_000.0,
        "operating_cost": 460_000.0,
    },
    {
        "name": "Chattogram DC",
        "latitude": 22.3569,
        "longitude": 91.7832,
        "capacity": 35_000.0,
        "operating_cost": 580_000.0,
    },
]

_CUSTOMER_COUNT = 520


def _customer_name(region: str, i: int) -> str:
    return f"{region} Retail {i:03d}"


def build_demo_payload() -> dict:
    """Generate the demo network deterministically (no DB involved)."""
    rng = np.random.default_rng(DEMO_SEED)

    customers: list[dict] = []
    idx = 0
    for region, lat, lon, share, spread, scale in _CLUSTERS:
        n = max(1, int(round(_CUSTOMER_COUNT * share)))
        lats = rng.normal(lat, spread, n)
        lons = rng.normal(lon, spread, n)
        # Lognormal demand: many small shops, a few large accounts.
        demand = rng.lognormal(mean=np.log(16.5 * scale), sigma=0.55, size=n)
        demand = np.clip(demand, 3.0, 200.0)
        prio = rng.choice([1, 2, 3], size=n, p=[0.18, 0.62, 0.20])
        for k in range(n):
            idx += 1
            customers.append(
                {
                    "name": _customer_name(region, k + 1),
                    "latitude": round(float(lats[k]), 5),
                    "longitude": round(float(lons[k]), 5),
                    "daily_demand": round(float(demand[k]), 2),
                    "priority": int(prio[k]),
                    "region": region,
                }
            )

    vehicles: list[dict] = []
    for i in range(10):
        vehicles.append(
            {
                "name": f"Truck T-{i + 1:02d}",
                "capacity": 420.0,
                "operating_cost": round(float(rng.uniform(28.0, 32.0)), 2),
                "speed": round(float(rng.uniform(32.0, 38.0)), 1),
                "fixed_daily_cost": 2800.0,
            }
        )
    for i in range(15):
        cap = float(rng.choice([180.0, 220.0, 260.0]))
        vehicles.append(
            {
                "name": f"Van V-{i + 1:02d}",
                "capacity": cap,
                "operating_cost": round(float(rng.uniform(18.0, 24.0)), 2),
                "speed": round(float(rng.uniform(36.0, 45.0)), 1),
                "fixed_daily_cost": 1600.0,
            }
        )

    warehouses = []
    for w in _WAREHOUSES:
        warehouses.append({**w, "current_inventory": round(w["capacity"] * 0.62, 1)})

    return {
        "business": {"name": DEMO_BUSINESS_NAME, "currency": "BDT", "is_demo": True},
        "warehouses": warehouses,
        "customers": customers,
        "vehicles": vehicles,
    }


def get_demo_business(db: Session) -> Business | None:
    return db.query(Business).filter(Business.is_demo.is_(True)).first()


def seed_demo(db: Session, force: bool = False) -> Business:
    """Create (or recreate) the demo business. Idempotent unless force=True."""
    existing = get_demo_business(db)
    if existing is not None:
        if not force:
            return existing
        # Idempotent reset: remove EVERY demo business (and its cascaded data)
        # so repeated resets never leave duplicate demo companies behind.
        for demo in db.query(Business).filter(Business.is_demo.is_(True)).all():
            db.delete(demo)
        db.commit()

    payload = build_demo_payload()
    biz = Business(**payload["business"])
    db.add(biz)
    db.flush()

    for w in payload["warehouses"]:
        db.add(Warehouse(business_id=biz.id, **w))
    for c in payload["customers"]:
        db.add(Customer(business_id=biz.id, **c))
    for v in payload["vehicles"]:
        db.add(Vehicle(business_id=biz.id, **v))

    db.flush()
    db.add(
        Scenario(
            business_id=biz.id,
            name="Current Network",
            description="The network as it operates today. All comparisons are made against this.",
            base_configuration={},
            changes=[],
            is_baseline=True,
            source="manual",
        )
    )
    db.commit()
    db.refresh(biz)
    return biz

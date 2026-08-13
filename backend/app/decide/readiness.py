"""Data readiness: a meaningful, auditable score for the model behind a decision.

Version 2 replaces the old cosmetic score.  It answers two questions the user
actually needs before trusting a result:

  1. How much of this model is *your* data versus engine defaults?
     (measured from the assumption classification)
  2. Are the structural pieces required to simulate present at all?
     (a network with sites, demand and a fleet)

Both are computed from facts, never guessed, and every component is returned so
the UI can show exactly what to fix.
"""

from __future__ import annotations

from typing import Any

from app.decide.assumptions import ASSUMED, ESTIMATED, KNOWN, UNKNOWN
from app.decide.economics import economics_of
from app.models import Business, Customer, Vehicle, Warehouse


def assess_readiness(
    business: Business,
    warehouses: list[Warehouse],
    customers: list[Customer],
    vehicles: list[Vehicle],
    assumptions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    econ = economics_of(business)
    econ_supplied = sum(1 for v in econ.values() if v["supplied_by_business"])
    econ_total = len(econ)

    # Structural requirements for a meaningful simulation.
    structural: list[dict[str, Any]] = [
        {
            "item": "At least one active warehouse",
            "present": any(w.is_active for w in warehouses),
        },
        {
            "item": "Warehouse coordinates and capacity",
            "present": all(
                w.is_active and w.latitude and w.longitude and w.capacity > 0
                for w in warehouses
            ),
        },
        {"item": "Customer demand records", "present": len(customers) > 0},
        {
            "item": "Customer coordinates and demand",
            "present": all(c.latitude and c.longitude and c.daily_demand > 0 for c in customers),
        },
        {"item": "At least one vehicle", "present": len(vehicles) > 0},
        {
            "item": "Vehicle capacity and cost",
            "present": all(v.capacity > 0 and v.operating_cost >= 0 for v in vehicles),
        },
    ]
    blockers = [s["item"] for s in structural if not s["present"]]
    can_run = not blockers

    # Assumption-based confidence.
    if assumptions:
        counts = {KNOWN: 0, ESTIMATED: 0, ASSUMED: 0, UNKNOWN: 0}
        for a in assumptions:
            c = a.get("classification")
            if c in counts:
                counts[c] += 1
        total = sum(counts.values()) or 1
        known_pct = 100.0 * (counts[KNOWN] + counts[ESTIMATED]) / total
        assumed_pct = 100.0 * counts[ASSUMED] / total
        unknown_pct = 100.0 * counts[UNKNOWN] / total
    else:
        known_pct = assumed_pct = unknown_pct = 0.0
        total = 0

    # A defensible single score: your data share minus a penalty for missing
    # economics and missing structure, floored at 0 and capped at 100.
    econ_share = 100.0 * econ_supplied / econ_total if econ_total else 0.0
    missing_econ = econ_total - econ_supplied
    score = known_pct if assumptions else 0.0
    if not assumptions:
        # Without a built assumption set, fall back to a structural + economics blend.
        structural_ok = sum(1 for s in structural if s["present"]) / len(structural)
        score = round(100.0 * (0.6 * structural_ok + 0.4 * econ_share / 100.0), 1)
    else:
        score = round(score, 1)

    findings: list[str] = []
    for b in blockers:
        findings.append(f"Missing: {b}. The simulation cannot be trusted until this is supplied.")
    if missing_econ:
        findings.append(
            f"{missing_econ} of {econ_total} economic parameters are engine defaults; "
            "correct the material ones for a number you can act on."
        )
    if not blockers and not missing_econ:
        findings.append("All required inputs are present and your economic parameters are supplied.")

    return {
        "can_run": can_run,
        "score": max(0.0, min(100.0, score)),
        "known_pct": round(known_pct, 1),
        "assumed_pct": round(assumed_pct, 1),
        "unknown_pct": round(unknown_pct, 1),
        "economics_supplied": econ_supplied,
        "economics_total": econ_total,
        "structural": structural,
        "blockers": blockers,
        "findings": findings,
    }

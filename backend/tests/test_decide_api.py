"""HTTP-level smoke test of the decide API (prepare -> analyze -> poll -> read)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.main import app


def test_decide_api_flow():
    client = TestClient(app)

    # Ensure a demo business exists.
    biz = client.post("/api/demo/reset").json()
    business_id = biz["id"]

    changes = [
        {
            "type": "add_warehouse",
            "name": "Gazipur Site",
            "latitude": 23.9999,
            "longitude": 90.4203,
            "capacity": 20000.0,
            "operating_cost": 300000.0,
            "initial_inventory_ratio": 0.6,
        }
    ]

    # 1. Prepare: assumptions + readiness, no simulation.
    prep = client.post(
        "/api/decisions/prepare",
        json={
            "business_id": business_id,
            "question": "Open a Gazipur warehouse?",
            "decision_kind": "network_change",
            "changes": changes,
        },
    )
    assert prep.status_code == 200, prep.text
    body = prep.json()
    assert body["assumptions"]
    assert "score" in body["readiness"]
    assert body["change_text"]

    # 2. Analyze: persist + dispatch background job.
    analyze = client.post(
        "/api/decisions/analyze",
        json={
            "business_id": business_id,
            "question": "Open a Gazipur warehouse?",
            "title": "Open Gazipur warehouse",
            "decision_kind": "network_change",
            "changes": changes,
            "n_runs": 300,
            "alt_runs": 150,
            "sweep_runs": 80,
        },
    )
    assert analyze.status_code == 202, analyze.text
    analysis_id = analyze.json()["analysis_id"]

    # 3. Poll until done.
    deadline = time.time() + 120
    while time.time() < deadline:
        status = client.get(f"/api/decisions/analysis/{analysis_id}/status").json()
        if status["status"] in ("completed", "failed"):
            break
        time.sleep(0.5)
    assert status["status"] == "completed", status

    # 4. Read the analysis artifact.
    result = client.get(f"/api/decisions/analysis/{analysis_id}").json()
    assert result["verdict"]["label"]
    assert result["comparison"]["rows"]
    assert result["alternatives"]
    assert result["boundaries"]
    assert result["sensitivity"] is not None
    assert result["risk"]["warnings"] is not None

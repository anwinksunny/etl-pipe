"""FastAPI endpoint tests."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_root_and_health(client):
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["service"] == "banking-etl-api"

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert "sql" in health.json()


def test_summary_returns_dashboard_contract(client):
    payload = client.get("/api/summary").json()
    for key in ("pipeline", "trust_score", "quarantine", "fraud", "storage"):
        assert key in payload
    trust = payload["trust_score"]
    for key in (
        "overall",
        "raw_overall",
        "clean_overall",
        "completeness",
        "clean_completeness",
    ):
        assert key in trust


def test_trust_score_endpoints(client):
    latest = client.get("/api/trust-score").json()
    assert "overall" in latest

    history = client.get("/api/trust-score/history?limit=10").json()
    assert isinstance(history["items"], list)


def test_rule_catalogue_and_editing(client):
    catalogue = client.get("/api/rules").json()
    assert catalogue["count"] == 10
    assert {rule["reason"] for rule in catalogue["items"]} >= {
        "Missing Location",
        "Duplicate Transaction ID",
        "Invalid Status",
    }

    try:
        response = client.patch(
            "/api/rules/Missing%20Location",
            json={
                "description": "Location is required for velocity features.",
                "severity": "high",
                "auto_healable": False,
                "enabled": False,
            },
        )
        assert response.status_code == 200, response.text
        updated = response.json()
        assert updated["severity"] == "high"
        assert updated["enabled"] is False
        assert updated["auto_healable"] is False
        assert updated["customized"] is True

        listed = {
            rule["reason"]: rule for rule in client.get("/api/rules").json()["items"]
        }["Missing Location"]
        assert listed["description"] == "Location is required for velocity features."
        assert listed["enabled"] is False

        assert (
            client.patch("/api/rules/No%20Such%20Rule", json={"enabled": False}).status_code
            == 404
        )
        assert (
            client.patch(
                "/api/rules/Missing%20Location", json={"severity": "critical"}
            ).status_code
            == 422
        )
    finally:
        reset = client.delete("/api/rules/Missing%20Location")
        assert reset.status_code == 200
        assert reset.json()["customized"] is False


def test_quarantine_endpoints(client):
    breakdown = client.get("/api/quarantine/breakdown").json()
    assert "items" in breakdown and "total" in breakdown

    records = client.get("/api/quarantine?limit=5&offset=0").json()
    assert records["limit"] == 5
    assert records["offset"] == 0
    assert records["total"] >= len(records["items"])


def test_heal_plan_preview(client):
    plan = client.get("/api/heal/plan").json()
    assert "plan" in plan
    for step in plan["plan"]:
        assert step["patch_script"]
        assert step["repair_action"]


def test_auto_heal_requires_confirmation(client):
    response = client.post("/api/heal", json={"confirm": False})
    assert response.status_code == 400
    assert "confirm" in response.json()["detail"].lower()


def test_fraud_endpoints(client):
    alerts = client.get("/api/fraud/alerts?limit=5").json()
    assert "items" in alerts and "summary" in alerts

    metrics = client.get("/api/fraud/metrics").json()
    assert "available" in metrics
    if metrics["available"]:
        assert "test_metrics" in metrics


def test_transactions_endpoint_filters(client):
    response = client.get("/api/transactions?limit=5&fraud_only=true").json()
    assert response["limit"] == 5
    assert all(row["fraud_flag"] == 1 for row in response["items"])


def test_transactions_csv_export_streams_filtered_view(client):
    response = client.get("/api/transactions/export?search=__no_such_transaction__")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment;" in response.headers["content-disposition"]
    header = response.text.splitlines()[0]
    assert header.startswith("Transaction_ID,Account_Number,Amount,Timestamp")


def test_heal_rejects_empty_transaction_selection(client):
    response = client.post(
        "/api/heal",
        json={"transaction_ids": [], "confirm": True},
    )
    assert response.status_code == 422


def test_settings_round_trip(client):
    updated = client.put("/api/settings", json={"retention_days": 45}).json()
    assert updated["retention_days"] == "45"
    assert client.get("/api/settings").json()["retention_days"] == "45"


def test_job_endpoints_list_and_404(client):
    jobs = client.get("/api/jobs").json()
    assert "items" in jobs
    assert client.get("/api/jobs/does-not-exist").status_code == 404


def test_unknown_run_returns_404(client):
    assert client.get("/api/pipeline/runs/run-missing").status_code == 404


def test_unhandled_errors_are_reported_as_json():
    """A plain-text 500 leaves the dashboard showing only "status code 500".

    The handler must therefore answer with a JSON ``detail`` naming the failure.
    """
    import asyncio

    from starlette.requests import Request

    from api.main import app

    handler = app.exception_handlers[Exception]
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/boom",
            "headers": [],
            "query_string": b"",
        }
    )

    response = asyncio.run(handler(request, ValueError("something broke")))

    assert response.status_code == 500
    assert response.media_type == "application/json"
    assert b"something broke" in response.body
    assert b"ValueError" in response.body
    assert b"/api/boom" in response.body

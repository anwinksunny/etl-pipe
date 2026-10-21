"""Fraud-detection endpoints: alerts, model metrics and on-demand scoring."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query

from api import services
from api.schemas import AlertResolution, ScoreRequest
from etl import config
from storage import repository

router = APIRouter(prefix="/api/fraud", tags=["fraud"])


@router.get("/alerts")
def alerts(
    limit: int = Query(default=50, ge=1, le=500),
    status: str | None = None,
    min_probability: float = Query(default=0.0, ge=0.0, le=1.0),
) -> dict:
    rows = repository.list_fraud_alerts(limit=limit, status=status, min_probability=min_probability)
    return {
        "items": rows,
        "count": len(rows),
        "summary": repository.fraud_alert_summary(),
    }


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int, payload: AlertResolution) -> dict:
    repository.resolve_fraud_alert(alert_id, payload.status)
    return {"id": alert_id, "status": payload.status, "resolved": True}


@router.get("/metrics")
def metrics() -> dict:
    """Evaluation report produced by the last training run."""
    path = config.MODEL_DIR / "fraud_metrics.json"
    if not path.exists():
        return {
            "available": False,
            "message": "No trained model yet. Run `python -m ml.train_fraud_model`.",
        }
    report = json.loads(path.read_text(encoding="utf-8"))
    return {"available": True, **report}


@router.post("/score")
def score(payload: ScoreRequest) -> dict:
    """Queue a scoring pass over the stored transactions."""
    job_id = services.submit_scoring(
        sample_limit=payload.sample_limit, max_alerts=payload.max_alerts
    )
    return {"job_id": job_id, "status": "queued", "detail": "Fraud scoring queued."}


@router.get("/alerts/{alert_id}")
def alert_detail(alert_id: int) -> dict:
    alert = repository.get_fraud_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail=f"Unknown alert: {alert_id}")
    return alert

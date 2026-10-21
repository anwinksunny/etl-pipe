"""Data-quality endpoints: Trust Score, quarantine, AI Advisor and Auto-Heal."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api import services
from api.schemas import HealRequest, RuleUpdate
from storage import repository

router = APIRouter(prefix="/api", tags=["data-quality"])


# ---------------------------------------------------------------------------
# Trust score
# ---------------------------------------------------------------------------
@router.get("/trust-score")
def latest_trust_score(stage: str = Query(default="processed")) -> dict:
    row = repository.get_latest_trust_score(stage)
    if row is None:
        return {
            "stage": stage,
            "overall": 0.0,
            "completeness": 0.0,
            "validity": 0.0,
            "consistency": 0.0,
            "uniqueness": 0.0,
            "accuracy": 0.0,
            "recorded_at": None,
            "message": "No pipeline run has been recorded yet.",
        }
    return row


@router.get("/trust-score/history")
def trust_score_history(limit: int = Query(default=50, ge=1, le=500)) -> dict:
    rows = repository.get_trust_score_history(limit=limit)
    # Returned oldest-first so a chart can plot it directly.
    return {"items": list(reversed(rows)), "count": len(rows)}


# ---------------------------------------------------------------------------
# Quarantine rules
# ---------------------------------------------------------------------------
@router.get("/rules")
def quarantine_rules() -> dict:
    """Return the quarantine rule catalogue with operator overrides applied."""
    rows = repository.list_rules()
    return {"items": rows, "count": len(rows)}


@router.patch("/rules/{reason}")
def update_quarantine_rule(reason: str, payload: RuleUpdate) -> dict:
    """Persist editable fields for one rule (description, severity, healing, on/off)."""
    try:
        return repository.update_rule(reason, payload.model_dump(exclude_none=True))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown rule: {reason}") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.delete("/rules/{reason}")
def reset_quarantine_rule(reason: str) -> dict:
    """Remove an override and restore the shipped default for one rule."""
    try:
        return repository.clear_rule_override(reason)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown rule: {reason}") from None


# ---------------------------------------------------------------------------
# Quarantine
# ---------------------------------------------------------------------------
@router.get("/quarantine")
def quarantine(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    reason: str | None = None,
    include_repaired: bool = True,
) -> dict:
    rows = repository.list_quarantine(
        limit=limit, offset=offset, reason=reason, include_repaired=include_repaired
    )
    return {
        "items": rows,
        "count": len(rows),
        "total": repository.count_quarantine(
            reason=reason, include_repaired=include_repaired
        ),
        "limit": limit,
        "offset": offset,
    }


@router.get("/quarantine/breakdown")
def quarantine_breakdown() -> dict:
    rows = repository.quarantine_breakdown()
    return {
        "items": rows,
        "total": sum(int(row["total"]) for row in rows),
        "pending": sum(int(row["total"]) - int(row["repaired"] or 0) for row in rows),
    }


# ---------------------------------------------------------------------------
# AI ETL Advisor
# ---------------------------------------------------------------------------
@router.get("/advisor/reports")
def advisor_reports(limit: int = Query(default=20, ge=1, le=200)) -> dict:
    rows = repository.list_ai_reports(limit=limit)
    return {"items": rows, "count": len(rows)}


@router.get("/advisor/reports/{report_id}")
def advisor_report(report_id: str) -> dict:
    report = repository.get_ai_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Unknown report: {report_id}")
    return report


@router.post("/advisor/analyze")
def advisor_analyze() -> dict:
    """Diagnose the quarantine batch currently on disk."""
    job_id = services.submit_advisor_run()
    return {"job_id": job_id, "status": "queued", "detail": "Advisor analysis queued."}


# ---------------------------------------------------------------------------
# One-Click Auto-Heal
# ---------------------------------------------------------------------------
@router.get("/heal/plan")
def heal_plan() -> dict:
    """Preview the patch plan (no changes applied)."""
    return services.heal_plan()


@router.post("/heal")
def auto_heal(payload: HealRequest) -> dict:
    """Apply the AI-generated, whitelisted repair patches live."""
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Auto-Heal requires confirm=true.")
    job_id = services.submit_heal(
        reasons=payload.reasons,
        transaction_ids=payload.transaction_ids,
        confirm=True,
    )
    return {
        "job_id": job_id,
        "status": "queued",
        "detail": "Auto-Heal queued. Watch the Trust Score gauge for the update.",
    }


@router.get("/heal/events")
def heal_events(limit: int = Query(default=50, ge=1, le=200)) -> dict:
    rows = repository.list_heal_events(limit=limit)
    return {"items": rows, "count": len(rows)}

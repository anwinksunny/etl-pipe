"""Pydantic models for the FastAPI layer."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class PipelineRunRequest(BaseModel):
    sample_limit: int = Field(
        default=0,
        ge=0,
        description="Limit transaction rows read (0 = full dataset).",
    )
    run_advisor: bool = Field(default=True, description="Invoke the AI ETL Advisor afterwards.")
    auto_heal: bool = Field(default=False, description="Apply approved repairs right after diagnosis.")
    persist: bool = Field(default=True, description="Persist results to the storage layer.")


class RestartRequest(PipelineRunRequest):
    """Restart = wipe every derived artefact, then run the pipeline again.

    The uploaded raw extracts are never deleted; only parquet outputs and the
    store tables/documents the pipeline itself produced.
    """

    reset_store: bool = Field(
        default=True,
        description="Empty the relational tables and document collections first.",
    )
    clear_documents: bool = Field(
        default=True,
        description="Also clear AI reports, logs and the Auto-Heal audit trail.",
    )


class HealRequest(BaseModel):
    reasons: list[str] | None = Field(
        default=None,
        description="Quarantine reasons to repair. Omit to repair every auto-healable pattern.",
    )
    transaction_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Specific quarantined Transaction_IDs to repair. Takes precedence over reasons.",
    )
    confirm: bool = Field(
        default=True,
        description="Explicit confirmation that the generated patch may be applied.",
    )


class ScoreRequest(BaseModel):
    sample_limit: int = Field(default=50_000, ge=1)
    max_alerts: int = Field(default=200, ge=1, le=5000)


class RuleUpdate(BaseModel):
    description: str | None = Field(default=None, min_length=1, max_length=1000)
    severity: Literal["low", "medium", "high"] | None = None
    auto_healable: bool | None = None
    enabled: bool | None = None


class SettingsUpdate(BaseModel):
    auto_heal_enabled: bool | None = None
    fraud_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    advisor_provider: str | None = None
    notify_on_critical: bool | None = None
    retention_days: int | None = Field(default=None, ge=1)


class JobResponse(BaseModel):
    job_id: str
    status: str
    detail: str = ""
    result: dict[str, Any] | None = None
    error: str = ""


class AlertResolution(BaseModel):
    status: str = Field(default="resolved", pattern="^(open|reviewing|resolved|dismissed)$")

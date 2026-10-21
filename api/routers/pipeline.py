"""Pipeline execution and background-job endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api import services
from api.schemas import PipelineRunRequest, RestartRequest
from storage import repository

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])
jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.post("/run")
def trigger_run(payload: PipelineRunRequest) -> dict:
    """Queue one Extract -> Load run (optionally followed by diagnosis/healing)."""
    job_id = services.submit_pipeline_run(
        sample_limit=payload.sample_limit,
        run_advisor=payload.run_advisor,
        auto_heal=payload.auto_heal,
        persist=payload.persist,
    )
    return {"job_id": job_id, "status": "queued", "detail": "Pipeline run queued."}


@router.post("/restart")
def restart_pipeline(payload: RestartRequest) -> dict:
    """Reset every derived artefact and re-run the pipeline from the raw extracts.

    Returns ``409`` while another job is still executing so a restart cannot race
    a run that is already writing parquet output.
    """
    active = services.running_jobs()
    if active:
        raise HTTPException(
            status_code=409,
            detail=(
                "A job is still running ("
                + ", ".join(job["job_id"] for job in active)
                + "). Wait for it to finish before restarting the pipeline."
            ),
        )

    job_id = services.submit_restart(
        sample_limit=payload.sample_limit,
        run_advisor=payload.run_advisor,
        auto_heal=payload.auto_heal,
        persist=payload.persist,
        reset_store=payload.reset_store,
        clear_documents=payload.clear_documents,
    )
    return {
        "job_id": job_id,
        "status": "queued",
        "detail": "Pipeline restart queued: outputs cleared, then a fresh run.",
    }


@router.get("/stages")
def stages() -> dict:
    """The ordered ETL stage catalogue plus the latest run's measured timings."""
    return services.pipeline_stages()


@router.get("/runs")
def runs(limit: int = Query(default=20, ge=1, le=200)) -> dict:
    rows = repository.get_pipeline_runs(limit=limit)
    return {"items": rows, "count": len(rows)}


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    run = repository.get_pipeline_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    return run


@jobs_router.get("")
def list_jobs(limit: int = Query(default=20, ge=1, le=100)) -> dict:
    return {"items": services.list_jobs(limit=limit)}


@jobs_router.get("/{job_id}")
def job_status(job_id: str) -> dict:
    job = services.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown job: {job_id}")
    return job

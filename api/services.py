"""Orchestration used by both the REST endpoints and the CLI.

Long-running work (ETL runs, Auto-Heal, model scoring) executes on a small
thread pool so the API stays responsive; progress is streamed over WebSocket and
every job's status is queryable through ``/api/jobs/{job_id}``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable

from ai_advisor import advisor as advisor_module
from ai_advisor import healing
from etl import config
from etl.pipeline import annotate, clean, extract, split, trust_score, unify, write_parquet
from etl.spark_session import get_spark
from etl.validate.rules import set_rule_overrides
from storage import repository

from .manager import manager

logger = logging.getLogger(__name__)

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pipeline")
_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()

#: How many scored/clean rows are mirrored into the relational store per run.
STORE_LIMIT = 5_000

#: The ordered ETL stages. Declared once so ``/api/pipeline/stages`` and the
#: dashboard's processing diagram describe the pipeline identically.
STAGES: list[dict[str, str]] = [
    {
        "key": "extract",
        "label": "Extract",
        "description": "Read the uploaded customers, accounts and transactions extracts with explicit schemas.",
    },
    {
        "key": "clean",
        "label": "Clean",
        "description": "Normalise casing and whitespace, parse multi-format timestamps, coerce data types.",
    },
    {
        "key": "validate",
        "label": "Validate",
        "description": "Apply the enabled business rules and annotate every failing record with a reason.",
    },
    {
        "key": "join",
        "label": "Join",
        "description": "Join transactions to accounts and customers into one analytics-ready frame.",
    },
    {
        "key": "trust-score",
        "label": "Trust Score",
        "description": "Score completeness, validity, consistency, uniqueness and accuracy.",
    },
    {
        "key": "load",
        "label": "Load",
        "description": "Write the cleaned, quarantine and unified parquet outputs atomically.",
    },
    {
        "key": "advisor",
        "label": "AI Advisor",
        "description": "Diagnose each quarantine pattern and generate a scoped repair patch.",
    },
    {
        "key": "heal",
        "label": "Auto-Heal",
        "description": "Apply only the whitelisted repairs to the quarantined rows.",
    },
    {
        "key": "storage",
        "label": "Storage",
        "description": "Mirror runs, quarantine and transactions into PostgreSQL and MongoDB.",
    },
]


class _Stage:
    """Times one pipeline stage and streams its 0–100 progress to the dashboard."""

    def __init__(self, job_id: str, stage: str, detail: str, timings: dict[str, float]) -> None:
        self.job_id = job_id
        self.stage = stage
        self.detail = detail
        self.timings = timings
        self.started = 0.0

    def report(self, percent: float, detail: str | None = None) -> None:
        """Publish a checkpoint inside the current stage."""
        _progress(
            self.job_id,
            detail or self.detail,
            stage=self.stage,
            progress=percent,
        )

    def __enter__(self) -> "_Stage":
        self.started = time.perf_counter()
        self.report(0)
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        self.timings[self.stage] = round(time.perf_counter() - self.started, 3)
        if not exc_info or exc_info[0] is None:
            self.report(100, f"{self.detail} — done")
        return False


# ---------------------------------------------------------------------------
# Job registry
# ---------------------------------------------------------------------------
def _new_job(name: str) -> str:
    job_id = f"job-{uuid.uuid4().hex[:10]}"
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "job_id": job_id,
            "name": name,
            "status": "queued",
            "detail": "queued",
            "stage": None,
            "progress": 0.0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": None,
            "result": None,
            "error": "",
        }
    return job_id


def _update_job(job_id: str, **changes: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job:
            job.update(changes)


def get_job(job_id: str) -> dict | None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


def list_jobs(limit: int = 20) -> list[dict]:
    with _JOBS_LOCK:
        jobs = list(_JOBS.values())
    jobs.sort(key=lambda job: job["started_at"], reverse=True)
    return jobs[:limit]


def _progress(
    job_id: str,
    detail: str,
    *,
    stage: str | None = None,
    progress: float | None = None,
    **extra: Any,
) -> None:
    """Record and broadcast a stage checkpoint.

    ``progress`` is the percentage inside the *current* stage (0–100); it resets
    to zero whenever a new stage starts so the dashboard never shows the
    previous stage's completed bar while the next one is running.
    """
    changes: dict[str, Any] = {"status": "running", "detail": detail}
    if stage is not None:
        changes["stage"] = stage
        if progress is None:
            progress = 0.0
    if progress is not None:
        progress = max(0.0, min(100.0, float(progress)))
        changes["progress"] = round(progress, 1)
    _update_job(job_id, **changes)
    payload: dict[str, Any] = {"job_id": job_id, "detail": detail}
    if stage is not None:
        payload["stage"] = stage
    if progress is not None:
        payload["progress"] = round(progress, 1)
    manager.broadcast_sync("progress", {**payload, **extra})


def running_jobs() -> list[dict]:
    """Jobs that are queued or executing right now."""
    with _JOBS_LOCK:
        jobs = [dict(job) for job in _JOBS.values()]
    return [job for job in jobs if job.get("status") in {"queued", "running"}]


def submit(name: str, func: Callable[..., dict], *args: Any, **kwargs: Any) -> str:
    """Queue ``func`` and return its job id immediately."""
    job_id = _new_job(name)

    def runner() -> None:
        _update_job(job_id, status="running", detail="starting")
        try:
            result = func(job_id, *args, **kwargs)
            _update_job(
                job_id,
                status="completed",
                detail="completed",
                progress=100.0,
                result=result,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            manager.broadcast_sync("job_completed", {"job_id": job_id, "name": name, "result": result})
        except Exception as exc:  # pragma: no cover - surfaced through the API
            logger.error("Job %s (%s) failed: %s", job_id, name, traceback.format_exc())
            _update_job(
                job_id,
                status="failed",
                detail="failed",
                error=str(exc),
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            manager.broadcast_sync("job_failed", {"job_id": job_id, "name": name, "error": str(exc)})

    _EXECUTOR.submit(runner)
    return job_id


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------
def run_pipeline_job(
    job_id: str,
    *,
    sample_limit: int = 0,
    run_advisor: bool = True,
    auto_heal: bool = False,
    persist: bool = True,
) -> dict:
    """Execute Extract -> Clean -> Validate -> Join -> Load, then diagnose."""
    started_at = datetime.now(timezone.utc)
    timings: dict[str, float] = {}
    spark = get_spark()

    with _Stage(job_id, "extract", "Extracting raw extracts", timings) as stage:
        raw = extract(spark, sample_limit or None, progress=stage.report)

    with _Stage(job_id, "clean", "Cleaning and type-coercing records", timings) as stage:
        cleaned = clean(raw, progress=stage.report)

    with _Stage(job_id, "validate", "Validating business rules and quarantining", timings) as stage:
        set_rule_overrides(repository.load_rule_overrides())
        stage.report(10, "Applying the business rules to every transaction")
        annotated = annotate(cleaned["transactions"], cleaned["accounts"])
        stage.report(45, "Splitting clean rows from held-back rows")
        processed, quarantine = split(annotated)
        # Materialise here so Validate — not the later scoring stage — is the
        # stage that actually executes the extract/clean/rule work in Spark.
        stage.report(65, "Counting validated rows")
        total = annotated.count()
        stage.report(100, "Validation complete")

    with _Stage(job_id, "join", "Joining transactions to accounts and customers", timings) as stage:
        stage.report(15, "Joining transactions to account owners")
        unified = unify(processed, cleaned["accounts"], cleaned["customers"])
        stage.report(65, "Counting joined rows")
        unified_count = unified.count()
        stage.report(100, "Join complete")

    with _Stage(job_id, "trust-score", "Scoring data quality", timings) as stage:
        stage.report(8, "Grouping held-back rows by error pattern")
        breakdown_rows = quarantine.groupBy("Quarantine_Reason").count().collect()
        breakdown = {row["Quarantine_Reason"]: row["count"] for row in breakdown_rows}
        quarantined = sum(breakdown.values())
        stage.report(28, "Scoring the raw source extracts")
        # The raw score must describe the source extracts, not the cleaned
        # frames, otherwise it cannot answer "how trustworthy is the input?".
        raw_scores = trust_score(raw["transactions"], raw["accounts"])
        stage.report(55, "Scoring the cleaned dataset")
        clean_scores = trust_score(
            processed,
            cleaned["accounts"],
            coverage=(total - quarantined) / total if total else None,
        )
        stage.report(82, "Scoring the held-back batch")
        batch_scores = trust_score(quarantine.drop("Quarantine_Reason"), cleaned["accounts"])
        stage.report(100, "Trust scores ready")

    run_id = f"run-{uuid.uuid4().hex[:12]}"
    stats = {
        "run_id": run_id,
        "started_at": started_at.isoformat(),
        "finished_at": started_at.isoformat(),
        "duration_seconds": 0.0,
        "sample_limit": sample_limit,
        "total_records": total,
        "processed_records": total - quarantined,
        "quarantined_records": quarantined,
        "repaired_records": 0,
        "unified_records": unified_count,
        "quarantine_breakdown": breakdown,
        "raw_trust_score": raw_scores,
        "trust_score": clean_scores,
        "quarantine_trust_score": batch_scores,
        "spark_master": spark.sparkContext.master,
        # Same dict object as ``timings``: stages that run below are timed into
        # the payload the dashboard reads back for its stage-timing chart.
        "stage_timings": timings,
        "status": "success",
        "error": "",
    }

    with _Stage(job_id, "load", "Writing parquet outputs", timings) as stage:
        config.ensure_directories()
        stage.report(10, "Writing the cleaned transactions parquet")
        write_parquet(processed, config.TRANSACTIONS_PARQUET)
        stage.report(45, "Writing the held-back rows parquet")
        write_parquet(quarantine, config.QUARANTINE_PARQUET)
        stage.report(75, "Writing the unified transactions parquet")
        write_parquet(unified, config.UNIFIED_PARQUET)
        stage.report(100, "Parquet outputs written")

    report: dict | None = None
    if run_advisor:
        with _Stage(job_id, "advisor", "Running the AI ETL Advisor", timings) as stage:
            report = advisor_module.analyze(
                breakdown=breakdown,
                trust_score=clean_scores,
                quarantine=quarantine,
                persist=True,
                progress=stage.report,
            )

    heal_report: dict | None = None
    if auto_heal and breakdown:
        with _Stage(job_id, "heal", "Applying approved Auto-Heal patches", timings):
            heal_report = run_heal_job(
                job_id,
                reasons=None,
                confirm=True,
                processed=processed,
                quarantine=quarantine,
                accounts=cleaned["accounts"],
                customers=cleaned["customers"],
                persist=False,
            )
        healed_count = heal_report.get("healed_records", 0)
        stats["repaired_records"] = healed_count
        stats["processed_records"] = (total - quarantined) + healed_count
        stats["quarantined_records"] = quarantined - healed_count
        stats["trust_score"] = heal_report.get("trust_score", clean_scores)
        quarantine = spark.read.parquet(str(config.QUARANTINE_PARQUET))
        unified = spark.read.parquet(str(config.UNIFIED_PARQUET))
        stats["unified_records"] = unified.count()

    stats["finished_at"] = datetime.now(timezone.utc).isoformat()
    stats["duration_seconds"] = round(sum(timings.values()), 3)
    stats_obj = SimpleNamespace(**stats)

    if persist:
        _progress(job_id, "Persisting to PostgreSQL / MongoDB", stage="storage")
        storage_started = time.perf_counter()

        if heal_report:
            auto_healable = [
                outcome["reason"]
                for outcome in heal_report.get("outcomes", [])
                if outcome.get("status") == "repaired"
            ]
            if auto_healable:
                repository.mark_quarantine_repaired(auto_healable)
            repository.store_heal_event(heal_report)
            if heal_report.get("batch_trust_score_after"):
                repository.save_trust_score(
                    run_id, "healed", heal_report["batch_trust_score_after"]
                )
            _progress(job_id, "Auto-Heal history saved", stage="storage", progress=10)

        # Keep the batch gauges honest even before the first heal runs: the
        # "before" score is whatever the latest quarantine batch scores.
        _progress(job_id, "Saving the trust-score history", stage="storage", progress=20)
        repository.save_trust_score(run_id, "quarantine", batch_scores)
        repository.clear_quarantine()
        _progress(
            job_id,
            f"Mirroring {min(quarantined, STORE_LIMIT):,} held-back rows to PostgreSQL",
            stage="storage",
            progress=35,
        )
        repository.store_quarantine(quarantine.limit(STORE_LIMIT).collect(), run_id)
        _progress(
            job_id,
            f"Mirroring {min(unified_count, STORE_LIMIT):,} clean transactions to PostgreSQL",
            stage="storage",
            progress=70,
        )
        try:
            repository.store_transactions(unified.limit(STORE_LIMIT).collect())
        except Exception as exc:  # pragma: no cover - storage is best-effort here
            logger.warning("Could not mirror transactions: %s", exc)
        _progress(job_id, "Saving the pipeline run metadata", stage="storage", progress=90)

        # The run row is written last on purpose: recording the storage timing
        # first means the payload the dashboard reads back already contains it.
        timings["storage"] = round(time.perf_counter() - storage_started, 3)
        stats["duration_seconds"] = round(sum(timings.values()), 3)
        stats_obj.duration_seconds = stats["duration_seconds"]
        repository.persist_pipeline_run(stats_obj)
        _progress(job_id, "PostgreSQL / MongoDB storage complete", stage="storage", progress=100)

    manager.broadcast_sync(
        "trust_score",
        {
            "run_id": run_id,
            # The event keeps its existing meaning: the processed score that
            # moved. The source score is included separately for consumers that
            # need the headline value.
            "overall": stats["trust_score"].get("Overall"),
            "raw_overall": raw_scores.get("Overall"),
            "clean_overall": stats["trust_score"].get("Overall"),
            "completeness": stats["trust_score"].get("Completeness"),
            "validity": stats["trust_score"].get("Validity"),
            "consistency": stats["trust_score"].get("Consistency"),
            "uniqueness": stats["trust_score"].get("Uniqueness"),
            "accuracy": stats["trust_score"].get("Accuracy"),
            "quarantine_overall": batch_scores.get("Overall"),
        },
    )
    manager.broadcast_sync("pipeline", {"run_id": run_id, "status": "success", **stats})

    return {
        "run_id": run_id,
        "total_records": total,
        "processed_records": stats["processed_records"],
        "quarantined_records": quarantined,
        "unified_records": stats["unified_records"],
        "trust_score": stats["trust_score"],
        "raw_trust_score": raw_scores,
        "quarantine_trust_score": batch_scores,
        "quarantine_breakdown": breakdown,
        "stage_timings": timings,
        "duration_seconds": stats["duration_seconds"],
        "spark_master": stats["spark_master"],
        "advisor_report": report,
        "heal_report": heal_report,
    }


def submit_pipeline_run(**kwargs: Any) -> str:
    return submit("pipeline_run", run_pipeline_job, **kwargs)


def pipeline_stages() -> dict:
    """The stage catalogue plus the latest run's measured timings."""
    runs = repository.get_pipeline_runs(limit=1)
    latest = runs[0] if runs else None

    timings: dict[str, Any] = {}
    if latest:
        payload = latest.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:  # pragma: no cover - defensive
                payload = None
        timings = (payload or {}).get("stage_timings") or {}

    total = sum(float(value or 0) for value in timings.values())
    items = []
    for order, stage in enumerate(STAGES):
        seconds = timings.get(stage["key"])
        available = seconds is not None and stage["key"] in timings
        items.append(
            {
                **stage,
                "order": order,
                "seconds": float(seconds) if available else None,
                "ran": available,
                "share_pct": round(float(seconds) / total * 100, 2) if available and total else 0.0,
            }
        )

    return {
        "items": items,
        "count": len(items),
        "latest_run_id": latest.get("run_id") if latest else None,
        "latest_run_at": latest.get("started_at") if latest else None,
        "latest_status": latest.get("status") if latest else "never-run",
        "total_seconds": round(total, 3),
    }


# ---------------------------------------------------------------------------
# Restart (reset every derived artefact, then run the pipeline again)
# ---------------------------------------------------------------------------
def run_restart_job(
    job_id: str,
    *,
    sample_limit: int = 0,
    run_advisor: bool = True,
    auto_heal: bool = False,
    persist: bool = True,
    reset_store: bool = True,
    clear_documents: bool = True,
) -> dict:
    """Wipe generated state and immediately re-run the pipeline from the raw CSVs.

    The uploaded extracts are never touched: only parquet outputs and the derived
    store tables/documents are removed.
    """
    active = [job for job in running_jobs() if job["job_id"] != job_id]
    if active:
        raise RuntimeError(
            "Another job is still running ("
            + ", ".join(job["job_id"] for job in active)
            + "). Wait for it to finish before restarting the pipeline."
        )

    _progress(job_id, "Deleting generated parquet outputs", stage="reset", progress=10)
    removed = config.reset_outputs()

    cleared: dict[str, Any] = {}
    if reset_store:
        _progress(
            job_id,
            "Clearing the relational and document stores",
            stage="reset",
            progress=45,
        )
        cleared = repository.reset_all(clear_documents=clear_documents)
    _progress(job_id, "Reset complete; starting a fresh run", stage="reset", progress=100)

    result = run_pipeline_job(
        job_id,
        sample_limit=sample_limit,
        run_advisor=run_advisor,
        auto_heal=auto_heal,
        persist=persist,
    )
    result["reset"] = {
        "artifacts_removed": removed,
        "cleared": cleared,
        "restarted_at": datetime.now(timezone.utc).isoformat(),
    }
    manager.broadcast_sync(
        "restart",
        {"job_id": job_id, "artifacts_removed": removed, "cleared": cleared},
    )
    return result


def submit_restart(**kwargs: Any) -> str:
    return submit("pipeline_restart", run_restart_job, **kwargs)


# ---------------------------------------------------------------------------
# Auto-heal
# ---------------------------------------------------------------------------
def run_heal_job(
    job_id: str,
    *,
    reasons: list[str] | None = None,
    transaction_ids: list[str] | None = None,
    confirm: bool = True,
    processed=None,
    quarantine=None,
    accounts=None,
    customers=None,
    persist: bool = True,
) -> dict:
    """Apply every approved repair for the requested quarantine patterns."""
    if not confirm:
        raise ValueError("Auto-Heal requires explicit confirmation.")

    set_rule_overrides(repository.load_rule_overrides())
    spark = get_spark()

    if processed is None:
        if not config.TRANSACTIONS_PARQUET.exists():
            raise FileNotFoundError(
                "No processed dataset found. Run the pipeline before invoking Auto-Heal."
            )
        processed = spark.read.parquet(str(config.TRANSACTIONS_PARQUET))
    if quarantine is None:
        if not config.QUARANTINE_PARQUET.exists():
            raise FileNotFoundError("No quarantine batch found. Run the pipeline first.")
        quarantine = spark.read.parquet(str(config.QUARANTINE_PARQUET))
    if accounts is None or customers is None:
        raw_cleaned = clean(extract(spark))
        if accounts is None:
            accounts = raw_cleaned["accounts"]
        if customers is None:
            customers = raw_cleaned["customers"]

    if transaction_ids is not None:
        ids = [str(value).strip() for value in transaction_ids if str(value).strip()]
        if not ids:
            raise ValueError("Auto-Heal selected records requires at least one Transaction_ID.")
        heal_scope = quarantine.filter(quarantine["Transaction_ID"].isin(ids))
        selected_count = heal_scope.count()
        if selected_count == 0:
            raise ValueError("None of the selected records are still in quarantine.")
        remaining_source = quarantine.filter(~quarantine["Transaction_ID"].isin(ids))
        reasons = [
            row["Quarantine_Reason"]
            for row in heal_scope.select("Quarantine_Reason").distinct().collect()
        ]
        _progress(
            job_id,
            f"Repairing {selected_count} selected record(s)",
            stage="heal",
            progress=10,
        )
    else:
        heal_scope = quarantine
        remaining_source = None
        if reasons is None:
            reasons = [
                row["Quarantine_Reason"]
                for row in quarantine.select("Quarantine_Reason").distinct().collect()
            ]

    auto_healable = [
        reason
        for reason in reasons
        if (rule := healing.rule_for(reason)) and rule.auto_healable and healing.is_approved(rule.repair)
    ]
    refused = [reason for reason in reasons if reason not in auto_healable]

    _progress(
        job_id,
        f"Applying {len(auto_healable)} approved repair(s)",
        stage="heal",
        progress=25,
    )
    combined, healed_rows, remaining, report = healing.heal(
        processed, heal_scope, reasons=auto_healable, accounts=accounts
    )
    if remaining_source is not None:
        remaining = remaining_source.unionByName(remaining)
    # Materialise before writing: the parquet swap below deletes the directory
    # these frames lazily read from, so they must be cached first.
    combined = combined.persist()
    remaining = remaining.persist()
    _progress(job_id, "Materialising the repaired and remaining rows", stage="heal", progress=50)
    combined.count()
    remaining.count()
    _progress(job_id, "Recomputing the Data Trust Score", stage="heal", progress=65)

    for reason in refused:
        rule = healing.rule_for(reason)
        report.setdefault("outcomes", []).append(
            {
                "reason": reason,
                "status": "refused",
                "records": heal_scope.filter(f"Quarantine_Reason = '{reason}'").count(),
                "detail": f"{rule.repair if rule else 'unknown'} requires human approval.",
            }
        )

    # Coverage: repaired rows merge back into the processed frame, so the score
    # climbs back towards 100 exactly as fast as the quarantine backlog clears.
    combined_count = combined.count()
    remaining_count = remaining.count()
    total_records = combined_count + remaining_count
    new_scores = trust_score(
        combined,
        accounts,
        coverage=(combined_count / total_records) if total_records else None,
    )
    batch_before = trust_score(quarantine.drop("Quarantine_Reason"), accounts)
    # Only rows the patches actually repaired are scored for the "after" gauge;
    # anything refused stays visible as remaining quarantine work.
    healed_count = healed_rows.count()
    if healed_count:
        batch_after = trust_score(healed_rows, accounts)
    else:
        batch_after = {
            "Completeness": 100.0,
            "Validity": 100.0,
            "Consistency": 100.0,
            "Uniqueness": 100.0,
            "Accuracy": 100.0,
            "Overall": 100.0,
        }

    # Refused patterns (appended above) count as outstanding work, so the
    # coverage percentage must be computed after they are known.
    refused_count = sum(
        int(outcome.get("records", 0) or 0)
        for outcome in report.get("outcomes", [])
        if outcome.get("status") == "refused"
    )
    report["trust_score"] = new_scores
    processed_count = processed.count()
    quarantine_count = quarantine.count()
    before_total = processed_count + quarantine_count
    report["previous_trust_score"] = trust_score(
        processed,
        accounts,
        coverage=(processed_count / before_total) if before_total else None,
    )
    report["batch_trust_score_before"] = batch_before
    report["batch_trust_score_after"] = batch_after
    report["healed_records"] = healed_count
    report["refused_records"] = refused_count
    report["batch_coverage"] = round(
        healed_count / max(healed_count + refused_count, 1) * 100, 2
    )

    _progress(job_id, "Writing repaired data", stage="load", progress=85)
    write_parquet(combined, config.TRANSACTIONS_PARQUET)
    write_parquet(remaining, config.QUARANTINE_PARQUET)
    unified_healed = unify(combined, accounts, customers)
    write_parquet(unified_healed, config.UNIFIED_PARQUET)

    if persist:
        repository.mark_quarantine_repaired(auto_healable)
        repository.store_heal_event(report)
        repository.save_trust_score(None, "processed", new_scores)
        repository.save_trust_score(None, "quarantine", batch_before)
        repository.save_trust_score(None, "healed", batch_after)
        # The remaining batch is now the authoritative quarantine state; replace
        # rather than append so the pending count cannot drift upwards.
        repository.clear_quarantine()
        repository.store_quarantine(remaining.limit(STORE_LIMIT).collect())
        try:
            repository.store_transactions(unified_healed.limit(STORE_LIMIT).collect())
        except Exception as exc:  # pragma: no cover
            logger.warning("Could not mirror repaired transactions: %s", exc)

    _progress(job_id, "Auto-Heal complete", stage="heal", progress=100)
    manager.broadcast_sync("heal", report)
    manager.broadcast_sync(
        "trust_score",
        {
            "overall": new_scores.get("Overall"),
            "previous_overall": report["previous_trust_score"].get("Overall"),
            "batch_before": batch_before.get("Overall"),
            "batch_after": batch_after.get("Overall"),
            "completeness": new_scores.get("Completeness"),
            "validity": new_scores.get("Validity"),
            "consistency": new_scores.get("Consistency"),
            "uniqueness": new_scores.get("Uniqueness"),
            "accuracy": new_scores.get("Accuracy"),
        },
    )
    return report


def submit_heal(
    reasons: list[str] | None = None,
    transaction_ids: list[str] | None = None,
    confirm: bool = True,
) -> str:
    return submit(
        "auto_heal",
        run_heal_job,
        reasons=reasons,
        transaction_ids=transaction_ids,
        confirm=confirm,
    )


# ---------------------------------------------------------------------------
# Advisory / scoring
# ---------------------------------------------------------------------------
def run_advisor_job(job_id: str) -> dict:
    """Re-run the AI ETL Advisor on the quarantine currently on disk."""
    set_rule_overrides(repository.load_rule_overrides())
    spark = get_spark()
    if not config.QUARANTINE_PARQUET.exists():
        raise FileNotFoundError("No quarantine batch found. Run the pipeline first.")

    quarantine = spark.read.parquet(str(config.QUARANTINE_PARQUET))
    _progress(job_id, "Sampling quarantined records", stage="advisor", progress=10)
    breakdown = {
        row["Quarantine_Reason"]: row["count"]
        for row in quarantine.groupBy("Quarantine_Reason").count().collect()
    }
    _progress(job_id, "Loading account references for validation", stage="advisor", progress=25)
    accounts = clean(extract(spark))["accounts"]
    processed_path = config.TRANSACTIONS_PARQUET
    scores = {}
    if processed_path.exists():
        processed_df = spark.read.parquet(str(processed_path))
        quarantine_count = quarantine.count()
        processed_count = processed_df.count()
        total_records = processed_count + quarantine_count
        scores = trust_score(
            processed_df,
            accounts,
            coverage=(processed_count / total_records) if total_records else None,
        )

    report = advisor_module.analyze(
        breakdown=breakdown,
        trust_score=scores,
        quarantine=quarantine,
        persist=True,
        # The pre-steps above already used 25% of the stage; scale the advisor's
        # own checkpoints into the remaining 75% so the bar never goes backwards.
        progress=lambda percent, detail: _progress(
            job_id, detail, stage="advisor", progress=25 + percent * 0.75
        ),
    )
    _progress(job_id, "AI Advisor report ready", stage="advisor", progress=100)
    manager.broadcast_sync("advisor", {"report_id": report["report_id"], "summary": report["summary"]})
    return report


def submit_advisor_run() -> str:
    return submit("advisor_run", run_advisor_job)


def run_scoring_job(job_id: str, *, sample_limit: int = 50_000, max_alerts: int = 200) -> dict:
    """Score transactions with the trained model and raise fraud alerts."""
    from ml import predict

    _progress(job_id, "Loading the trained fraud model", stage="fraud", progress=10)
    transactions = predict.load_default_transactions(sample=sample_limit)

    _progress(
        job_id,
        f"Scoring {sample_limit} transactions",
        stage="fraud",
        progress=45,
    )
    summary = predict.score_and_store(transactions, sample=sample_limit, max_alerts=max_alerts)

    _progress(job_id, "Fraud alerts ready", stage="fraud", progress=100)
    manager.broadcast_sync("fraud", summary)
    return summary


def submit_scoring(**kwargs: Any) -> str:
    return submit("fraud_scoring", run_scoring_job, **kwargs)


def heal_plan() -> dict:
    """Preview the patch plan without applying anything."""
    set_rule_overrides(repository.load_rule_overrides())
    quarantine_rows = repository.quarantine_breakdown()
    breakdown = {row["reason"]: int(row["total"]) for row in quarantine_rows}
    plan = healing.plan("preview", breakdown)
    return {
        "breakdown": breakdown,
        "plan": plan,
        "auto_healable_records": sum(
            step["affected_records"] for step in plan if step["auto_healable"]
        ),
    }

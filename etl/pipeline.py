"""End-to-end pipeline orchestration: extract -> clean -> validate -> join -> load.

The module is importable (used by the FastAPI backend and the tests) and also
runnable directly::

    python -m etl.pipeline --sample 200000

Every stage returns DataFrames so the same code runs on a single laptop or on
the 4-node Spark standalone cluster (``SPARK_MASTER=spark://<ip>:7077``).
"""

from __future__ import annotations

import argparse
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from . import config
from .schemas import (
    ACCOUNTS_SCHEMA,
    CUSTOMERS_SCHEMA,
    DATE_FORMATS,
    TIMESTAMP_FORMATS,
    TRANSACTIONS_SCHEMA,
)
from .spark_session import get_spark
from .validate.rules import VALID_STATUSES, VALID_TRANSACTION_TYPES, rule_for


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------
@dataclass
class PipelineStats:
    """Counters describing one pipeline run (persisted for the dashboard)."""

    run_id: str
    started_at: str
    finished_at: str = ""
    duration_seconds: float = 0.0
    sample_limit: int = 0
    total_records: int = 0
    processed_records: int = 0
    quarantined_records: int = 0
    repaired_records: int = 0
    unified_records: int = 0
    quarantine_breakdown: dict[str, int] = field(default_factory=dict)
    #: trust score of the typed-but-unrepaired data (the "before" gauge)
    raw_trust_score: dict[str, float] = field(default_factory=dict)
    #: trust score after quarantine/repair (the "after" gauge, target > 90%)
    trust_score: dict[str, float] = field(default_factory=dict)
    #: trust score of the quarantined batch itself (the "bad batch" gauge)
    quarantine_trust_score: dict[str, float] = field(default_factory=dict)
    stage_timings: dict[str, float] = field(default_factory=dict)
    spark_master: str = ""
    status: str = "success"
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _parse_multi(df: DataFrame, column: str, fmt_kind: str):
    """Parse ``column`` trying several formats; returns a timestamp/date column.

    Column order in the candidate list is stable, so the result is deterministic.
    """
    formats = TIMESTAMP_FORMATS if fmt_kind == "timestamp" else DATE_FORMATS
    # With ANSI mode disabled (see etl.spark_session) a failed parse yields NULL
    # instead of raising, so a genuinely broken value surfaces as
    # "Invalid Timestamp" rather than aborting the Spark job.
    parser = F.to_timestamp if fmt_kind == "timestamp" else F.to_date

    # ``coalesce`` returns the first successful parse attempt.
    cleaned = F.trim(F.regexp_replace(F.col(column), "\u00a0", " "))
    parsed = parser(cleaned, formats[0])
    for fmt in formats[1:]:
        parsed = F.coalesce(parsed, parser(cleaned, fmt))
    return parsed


ProgressCallback = Callable[[float, str], None]


def _report(progress: ProgressCallback | None, percent: float, detail: str) -> None:
    """Send a stage checkpoint when a caller wants live dashboard progress."""
    if progress is not None:
        progress(percent, detail)


def _blank_to_null(df: DataFrame, columns: list[str]) -> DataFrame:
    for column in columns:
        df = df.withColumn(
            column,
            F.when(F.trim(F.col(column)) == "", F.lit(None)).otherwise(F.col(column)),
        )
    return df


# ---------------------------------------------------------------------------
# Stage 1 - Extract
# ---------------------------------------------------------------------------
def extract(
    spark: SparkSession,
    sample_limit: int | None = None,
    progress: ProgressCallback | None = None,
) -> dict[str, DataFrame]:
    """Read the three raw CSV extracts as string DataFrames."""
    limit = config.SAMPLE_LIMIT if sample_limit is None else sample_limit

    _report(progress, 8, "Opening the customers extract")
    customers = spark.read.csv(str(config.CUSTOMERS_CSV), header=True, schema=CUSTOMERS_SCHEMA)
    _report(progress, 35, "Opening the accounts extract")
    accounts = spark.read.csv(str(config.ACCOUNTS_CSV), header=True, schema=ACCOUNTS_SCHEMA)
    _report(progress, 65, "Opening the transactions extract")
    transactions = spark.read.csv(
        str(config.TRANSACTIONS_CSV), header=True, schema=TRANSACTIONS_SCHEMA
    )

    if limit and limit > 0:
        _report(progress, 85, f"Limiting the run to {limit:,} transactions")
        transactions = transactions.limit(limit)

    _report(progress, 100, "Raw extracts ready")
    return {"customers": customers, "accounts": accounts, "transactions": transactions}


# ---------------------------------------------------------------------------
# Stage 2 - Clean (type coercion + normalisation)
# ---------------------------------------------------------------------------
def clean(
    raw: dict[str, DataFrame],
    progress: ProgressCallback | None = None,
) -> dict[str, DataFrame]:
    """Normalise casing/whitespace and coerce every column to its real type."""
    _report(progress, 5, "Cleaning the customers extract")
    customers = _blank_to_null(raw["customers"], ["Customer_ID", "Name", "City", "Phone_Number"])
    customers = (
        customers.withColumn("Customer_ID", F.upper(F.trim("Customer_ID")))
        .withColumn("City", F.initcap(F.trim("City")))
        .withColumn("Name", F.trim("Name"))
    )
    customers = customers.dropDuplicates(["Customer_ID"])
    _report(progress, 30, "Cleaning the accounts extract")

    accounts = _blank_to_null(raw["accounts"], ["Account_Number", "Customer_ID", "Account_Type"])
    accounts = (
        accounts.withColumn("Account_Number", F.upper(F.trim("Account_Number")))
        .withColumn("Customer_ID", F.upper(F.trim("Customer_ID")))
        .withColumn("Account_Type", F.initcap(F.trim("Account_Type")))
        .withColumn("Date_Opened", _parse_multi(accounts, "Date_Opened", "date"))
        .withColumn("Date_Opened_Raw", F.col("Date_Opened").cast("string"))
    )
    accounts = accounts.dropDuplicates(["Account_Number"])
    _report(progress, 60, "Cleaning and type-coercing transactions")

    transactions = _blank_to_null(
        raw["transactions"],
        [
            "Transaction_ID",
            "Account_Number",
            "Transaction_Type",
            "Status",
            "Beneficiary_Account",
            "Merchant_Category",
            "Device_ID",
            "Location_City",
        ],
    )
    transactions = (
        transactions.withColumn("Transaction_ID", F.upper(F.trim("Transaction_ID")))
        .withColumn("Account_Number", F.upper(F.trim("Account_Number")))
        .withColumn("Transaction_Type", F.initcap(F.trim("Transaction_Type")))
        .withColumn("Status", F.initcap(F.trim("Status")))
        .withColumn("Location_City", F.initcap(F.trim("Location_City")))
        .withColumn("Amount", F.col("Amount").cast("double"))
        .withColumn("Timestamp_Raw", F.trim(F.col("Timestamp")))
        .withColumn("Timestamp", _parse_multi(transactions, "Timestamp", "timestamp"))
    )

    _report(progress, 100, "Cleaned frames ready")
    return {"customers": customers, "accounts": accounts, "transactions": transactions}


# ---------------------------------------------------------------------------
# Stage 3 - Validate / annotate quarantine reasons
# ---------------------------------------------------------------------------
def annotate(
    transactions: DataFrame,
    accounts: DataFrame,
    *,
    drop_raw_columns: bool = True,
) -> DataFrame:
    """Attach ``Quarantine_Reason`` to every row that breaks a business rule.

    A row can break several rules; the first enabled rule in catalogue order
    wins so the quarantine payload stays a single, explainable reason per record.
    Rules disabled by an operator are skipped entirely.
    """
    valid_accounts = accounts.select("Account_Number").distinct().withColumn(
        "_ref_valid", F.lit(True)
    )

    # Duplicate detection: keep the first occurrence (by timestamp, then id) and
    # quarantine the later ones so ``deduplicate_keep_first`` can heal them.
    order = Window.partitionBy("Transaction_ID").orderBy(
        F.col("Timestamp").asc_nulls_last(), F.monotonically_increasing_id()
    )
    marked = transactions.withColumn("_occurrence", F.row_number().over(order))

    annotated = marked.join(valid_accounts, on="Account_Number", how="left")

    checks = (
        ("Missing Transaction ID", F.col("Transaction_ID").isNull()),
        ("Duplicate Transaction ID", F.col("_occurrence") > 1),
        ("Missing Amount", F.col("Amount").isNull()),
        ("Negative Amount", F.col("Amount") < 0),
        ("Invalid Account Reference", F.col("_ref_valid").isNull()),
        (
            "Invalid Timestamp",
            F.col("Timestamp").isNull() & F.col("Timestamp_Raw").isNotNull(),
        ),
        ("Future Transaction Timestamp", F.col("Timestamp") > F.current_timestamp()),
        ("Missing Location", F.col("Location_City").isNull()),
        (
            "Invalid Transaction Type",
            ~F.col("Transaction_Type").isin(*VALID_TRANSACTION_TYPES),
        ),
        ("Invalid Status", ~F.col("Status").isin(*VALID_STATUSES)),
    )

    reason = F.lit(None).cast("string")
    for rule_name, condition in reversed(checks):
        rule = rule_for(rule_name)
        if rule is None or not rule.enabled:
            continue
        reason = F.when(condition, F.lit(rule_name)).otherwise(reason)

    annotated = annotated.withColumn("Quarantine_Reason", reason).drop("_ref_valid")

    if drop_raw_columns:
        annotated = annotated.drop("Timestamp_Raw")

    return annotated


def split(annotated: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Split the annotated stream into clean (processed) and quarantined data."""
    processed = annotated.filter(F.col("Quarantine_Reason").isNull()).drop(
        "Quarantine_Reason", "_occurrence"
    )
    quarantine = annotated.filter(F.col("Quarantine_Reason").isNotNull()).drop("_occurrence")
    return processed, quarantine


# ---------------------------------------------------------------------------
# Stage 4 - Transform & join
# ---------------------------------------------------------------------------
def unify(processed: DataFrame, accounts: DataFrame, customers: DataFrame) -> DataFrame:
    """Join transactions -> accounts -> customers into analytics-ready rows."""
    account_projection = accounts.select(
        "Account_Number",
        "Customer_ID",
        "Account_Type",
        "Date_Opened",
    )
    customer_projection = customers.select(
        F.col("Customer_ID").alias("Customer_ID"),
        F.col("Name").alias("Customer_Name"),
        F.col("City").alias("Customer_City"),
        "Phone_Number",
    )

    return (
        processed.join(account_projection, on="Account_Number", how="inner")
        .join(customer_projection, on="Customer_ID", how="inner")
        .dropDuplicates(["Transaction_ID"])
    )


def quarantine_breakdown(quarantine: DataFrame) -> dict[str, int]:
    rows = quarantine.groupBy("Quarantine_Reason").count().collect()
    return {row["Quarantine_Reason"]: row["count"] for row in rows}


def trust_score(
    df: DataFrame,
    accounts: DataFrame,
    *,
    coverage: float | None = None,
) -> dict[str, float]:
    """Convenience wrapper around :mod:`ai_advisor.trust_score`."""
    from ai_advisor.trust_score import calculate_trust_score

    return calculate_trust_score(df, accounts, coverage=coverage)


# ---------------------------------------------------------------------------
# Stage 5 - Load
# ---------------------------------------------------------------------------
def write_parquet(df: DataFrame, path) -> None:
    """Write a parquet dataset atomically.

    The frame is written to a sibling temporary directory and only then swapped
    into place. Without this, an in-place ``overwrite`` of a path that the same
    lazy DataFrame lineage reads from fails mid-write (Spark deletes the source
    directory before its own tasks finish reading it).
    """
    import shutil
    import uuid
    from pathlib import Path

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.parent / f".{path.name}.staging-{uuid.uuid4().hex[:8]}"

    df.write.mode("overwrite").parquet(str(staging))
    if path.exists():
        shutil.rmtree(path)
    staging.rename(path)


def write_outputs(
    processed: DataFrame,
    quarantine: DataFrame,
    unified: DataFrame,
) -> None:
    config.ensure_directories()
    write_parquet(processed, config.TRANSACTIONS_PARQUET)
    write_parquet(quarantine, config.QUARANTINE_PARQUET)
    write_parquet(unified, config.UNIFIED_PARQUET)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
def run_pipeline(
    spark: SparkSession | None = None,
    *,
    sample_limit: int | None = None,
    write: bool = True,
    spark_master: str | None = None,
    run_advisor: bool = False,
) -> tuple[PipelineStats, dict[str, DataFrame]]:
    """Execute the full Extract -> Load run and return stats plus DataFrames."""
    from datetime import datetime, timezone
    import uuid

    spark = spark or get_spark()
    if spark_master:
        spark.conf.set("spark.master", spark_master)

    started = datetime.now(timezone.utc)
    stats = PipelineStats(
        run_id=f"run-{uuid.uuid4().hex[:12]}",
        started_at=started.isoformat(),
        sample_limit=sample_limit if sample_limit is not None else config.SAMPLE_LIMIT,
        spark_master=spark.sparkContext.master,
    )

    try:
        clock = time.perf_counter()
        raw = extract(spark, sample_limit)
        stats.stage_timings["extract"] = round(time.perf_counter() - clock, 3)

        clock = time.perf_counter()
        cleaned = clean(raw)
        stats.stage_timings["clean"] = round(time.perf_counter() - clock, 3)

        clock = time.perf_counter()
        annotated = annotate(cleaned["transactions"], cleaned["accounts"])
        processed, quarantine = split(annotated)
        stats.stage_timings["validate"] = round(time.perf_counter() - clock, 3)

        clock = time.perf_counter()
        unified = unify(processed, cleaned["accounts"], cleaned["customers"])
        stats.stage_timings["join"] = round(time.perf_counter() - clock, 3)

        clock = time.perf_counter()
        breakdown = quarantine_breakdown(quarantine)
        stats.quarantine_breakdown = breakdown
        stats.total_records = annotated.count()
        stats.quarantined_records = sum(breakdown.values())
        stats.processed_records = stats.total_records - stats.quarantined_records
        stats.unified_records = unified.count()
        # "Before": score the extracts exactly as they arrived, before cleaning
        # or type coercion. This is the source-data trust score.
        stats.raw_trust_score = trust_score(raw["transactions"], raw["accounts"])
        # "After": quarantined rows removed, remaining rows are rule-compliant.
        coverage = (
            stats.processed_records / stats.total_records if stats.total_records else None
        )
        stats.trust_score = trust_score(
            processed, cleaned["accounts"], coverage=coverage
        )
        # The quarantined batch is the low-score/demo subject that Auto-Heal repairs.
        stats.quarantine_trust_score = trust_score(
            quarantine.drop("Quarantine_Reason"), cleaned["accounts"]
        )
        # Keep this key identical to the API path (and the STAGES catalogue) so
        # the dashboard's stage chart renders both kinds of run consistently.
        stats.stage_timings["trust-score"] = round(time.perf_counter() - clock, 3)

        if write:
            clock = time.perf_counter()
            write_outputs(processed, quarantine, unified)
            stats.stage_timings["load"] = round(time.perf_counter() - clock, 3)

        if run_advisor:
            from ai_advisor.advisor import advise_on_quarantine

            clock = time.perf_counter()
            stats.trust_score = stats.trust_score or {}
            advise_on_quarantine(quarantine, stats=stats)
            stats.stage_timings["advisor"] = round(time.perf_counter() - clock, 3)

    except Exception as exc:  # pragma: no cover - defensive
        stats.status = "failed"
        stats.error = str(exc)

    finished = datetime.now(timezone.utc)
    stats.finished_at = finished.isoformat()
    stats.duration_seconds = round((finished - started).total_seconds(), 3)

    frames = {
        "customers": cleaned["customers"],
        "accounts": cleaned["accounts"],
        "transactions": cleaned["transactions"],
        "annotated": annotated,
        "processed": processed,
        "quarantine": quarantine,
        "unified": unified,
    }
    return stats, frames


#: How many clean/quarantined rows are mirrored into the relational store per run.
STORE_LIMIT = 5_000


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the banking ETL pipeline end to end.")
    parser.add_argument("--sample", type=int, default=None, help="Limit transaction rows read.")
    parser.add_argument("--no-write", action="store_true", help="Skip writing parquet outputs.")
    parser.add_argument("--advise", action="store_true", help="Run the AI ETL Advisor afterwards.")
    parser.add_argument("--persist", action="store_true", help="Persist stats to the storage layer.")
    args = parser.parse_args()

    stats, frames = run_pipeline(
        sample_limit=args.sample,
        write=not args.no_write,
        run_advisor=args.advise,
    )

    print("\n===== PIPELINE RESULT =====")
    print(f"run_id            : {stats.run_id}")
    print(f"status            : {stats.status}")
    print(f"records           : {stats.total_records}")
    print(f"processed         : {stats.processed_records}")
    print(f"quarantined       : {stats.quarantined_records}")
    print(f"unified (joined)  : {stats.unified_records}")
    print(f"duration (s)      : {stats.duration_seconds}")
    print("\n===== QUARANTINE BREAKDOWN =====")
    for reason, count in sorted(stats.quarantine_breakdown.items(), key=lambda kv: -kv[1]):
        print(f"{reason:32}: {count}")
    print("\n===== DATA TRUST SCORE (before -> after) =====")
    for dimension, score in stats.trust_score.items():
        if dimension == "Total_Records":
            print(f"{dimension:15}: {score} records")
            continue
        before = stats.raw_trust_score.get(dimension, "-")
        print(f"{dimension:15}: {before}% -> {score}%")
    batch_score = stats.quarantine_trust_score.get("Overall")
    print(f"Quarantine batch overall: {batch_score}% (the Auto-Heal demo subject)")
    if stats.error:
        print(f"\nERROR: {stats.error}")

    if args.persist:
        from storage.repository import (
            clear_quarantine,
            persist_pipeline_run,
            store_quarantine,
            store_transactions,
        )

        persist_pipeline_run(stats)
        # Keep the relational store in step with the parquet outputs so the API
        # and dashboard never serve a stale quarantine batch.
        clear_quarantine()
        store_quarantine(frames["quarantine"].limit(STORE_LIMIT).collect(), stats.run_id)
        try:
            store_transactions(frames["unified"].limit(STORE_LIMIT).collect())
        except Exception as exc:  # pragma: no cover - storage is best-effort here
            print(f"(transactions not mirrored: {exc})")
        print("\nRun, quarantine batch and transactions persisted to the storage layer.")


if __name__ == "__main__":
    main()

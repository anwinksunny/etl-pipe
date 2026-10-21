"""Five-dimension Data Trust Score.

The score answers the question the proposal's success metrics depend on:
*how trustworthy is this dataset?* It is computed from the same rule set the
pipeline enforces, so the number moves for a reason the dashboard can explain.

    completeness  - required columns are populated
    validity      - business rules hold (positive amount, non-future timestamp, ...)
    consistency   - categorical/referential values match the approved domains
    uniqueness    - Transaction_ID appears exactly once
    accuracy      - the row is attributable to a real account and a real amount

``Overall`` is the mean of the five dimensions (target > 90% on clean data).
"""

from __future__ import annotations

from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from etl.validate.rules import VALID_STATUSES, VALID_TRANSACTION_TYPES

#: Columns that must be populated for a transaction row to be complete.
REQUIRED_COLUMNS = (
    "Transaction_ID",
    "Account_Number",
    "Amount",
    "Timestamp",
    "Transaction_Type",
    "Status",
    "Location_City",
)

DIMENSIONS = ("Completeness", "Validity", "Consistency", "Uniqueness", "Accuracy")


def _has(df: DataFrame, column: str) -> bool:
    return column in df.columns


def _as_double(df: DataFrame, column: str) -> DataFrame:
    if _has(df, column):
        return df.withColumn(column, F.col(column).cast("double"))
    return df.withColumn(column, F.lit(None).cast("double"))


def _as_timestamp(df: DataFrame, column: str) -> DataFrame:
    if _has(df, column):
        return df.withColumn(column, F.col(column).cast("timestamp"))
    return df.withColumn(column, F.lit(None).cast("timestamp"))


def _percentage(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator * 100, 2)


def _apply_coverage(scores: dict[str, float], *, coverage: float) -> dict[str, float]:
    """Scale every dimension by how much of the input data survived quarantine.

    A score only reaches 100 by deleting all the bad rows — dropping data is
    itself a quality signal, so a run that quarantined rows should never report a
    perfect 100. ``coverage`` is ``survived / total``; ``Overall`` is recomputed
    from the scaled dimensions so it stays the mean of the five.
    """
    scaled = {
        dimension: round((scores.get(dimension, 0.0) * coverage), 2)
        for dimension in DIMENSIONS
    }
    scaled["Overall"] = round(sum(scaled[dimension] for dimension in DIMENSIONS) / len(DIMENSIONS), 2)
    scaled["Total_Records"] = scores.get("Total_Records", 0)
    return scaled


def calculate_trust_score(
    df: DataFrame,
    accounts: DataFrame | None = None,
    *,
    coverage: float | None = None,
) -> dict[str, float]:
    """Compute the five-dimension trust score for ``df``.

    ``df`` may be raw (string) or already-typed data; columns are cast defensively
    so the same function scores both the "before" and "after" states. When
    ``coverage`` (survived/processed over total input) is given and below 1, every
    dimension is scaled by it so a pipeline that dropped rows never scores a flat
    100.
    """
    df = (
        df.transform(lambda d: _as_double(d, "Amount"))
        .transform(lambda d: _as_timestamp(d, "Timestamp"))
        .cache()
    )

    # ``persist`` is a no-op on already-materialised frames; keep behaviour simple.
    df.persist()

    try:
        total = df.count()
        if total == 0:
            return {**{dim: 0.0 for dim in DIMENSIONS}, "Overall": 0.0, "Total_Records": 0}

        # -- Completeness -------------------------------------------------
        complete_expr = None
        for column in REQUIRED_COLUMNS:
            if not _has(df, column):
                continue
            condition = F.col(column).isNotNull() & (F.trim(F.col(column).cast("string")) != "")
            complete_expr = condition if complete_expr is None else (complete_expr & condition)
        complete = df.filter(complete_expr).count() if complete_expr is not None else 0
        completeness = _percentage(complete, total)

        # -- Validity -----------------------------------------------------
        validity_expr = F.lit(True)
        if _has(df, "Amount"):
            validity_expr = validity_expr & (F.col("Amount") > 0)
        if _has(df, "Timestamp"):
            validity_expr = validity_expr & (F.col("Timestamp") <= F.current_timestamp())
        if _has(df, "Transaction_Type"):
            validity_expr = validity_expr & F.col("Transaction_Type").isin(*VALID_TRANSACTION_TYPES)
        if _has(df, "Status"):
            validity_expr = validity_expr & F.col("Status").isin(*VALID_STATUSES)
        validity = _percentage(df.filter(validity_expr).count(), total)

        # -- Consistency --------------------------------------------------
        consistency_expr = F.lit(True)
        for column in ("Account_Number", "Transaction_ID"):
            if _has(df, column):
                consistency_expr = consistency_expr & F.col(column).isNotNull()
        if accounts is not None:
            valid_accounts = accounts.select("Account_Number").distinct()
            consistent = (
                df.select("Account_Number")
                .join(valid_accounts, on="Account_Number", how="inner")
                .count()
            )
        else:
            consistent = df.filter(consistency_expr).count()
        consistency = _percentage(consistent, total)

        # -- Uniqueness ---------------------------------------------------
        if _has(df, "Transaction_ID"):
            unique_ids = (
                df.filter(F.col("Transaction_ID").isNotNull())
                .select("Transaction_ID")
                .distinct()
                .count()
            )
        else:
            unique_ids = 0
        uniqueness = _percentage(unique_ids, total)

        # -- Accuracy -----------------------------------------------------
        accuracy_expr = F.col("Amount").isNotNull() if _has(df, "Amount") else F.lit(False)
        if accounts is not None and _has(df, "Account_Number"):
            valid_accounts = accounts.select("Account_Number").distinct()
            accurate = (
                df.join(valid_accounts, on="Account_Number", how="inner")
                .filter(accuracy_expr)
                .count()
            )
        else:
            accurate = df.filter(accuracy_expr).count()
        accuracy = _percentage(accurate, total)

        overall = round(
            (completeness + validity + consistency + uniqueness + accuracy) / 5,
            2,
        )

        result = {
            "Completeness": completeness,
            "Validity": validity,
            "Consistency": consistency,
            "Uniqueness": uniqueness,
            "Accuracy": accuracy,
            "Overall": overall,
            "Total_Records": total,
        }

        if coverage is not None and 0.0 <= coverage < 1.0:
            result = _apply_coverage(result, coverage=coverage)
        return result
    finally:
        df.unpersist()


# Backwards-compatible alias used by the original scripts.
calculate_raw_trust_score = calculate_trust_score


def score_from_counts(dimensions: dict[str, Any]) -> dict[str, float]:
    """Recompute ``Overall`` from an already-known set of dimensions."""
    known = [float(dimensions[dim]) for dim in DIMENSIONS if dim in dimensions]
    overall = round(sum(known) / len(known), 2) if known else 0.0
    return {**dimensions, "Overall": overall}


def main() -> None:
    """CLI: print the trust score of the raw and the processed transactions."""
    from etl import config
    from etl.pipeline import clean, extract
    from etl.spark_session import get_spark, stop_spark

    spark = get_spark("BankingETL-TrustScore")
    raw = extract(spark)
    cleaned = clean(raw)

    raw_score = calculate_trust_score(raw["transactions"], raw["accounts"])

    print("\n===== DATA TRUST SCORE (raw) =====")
    for dimension, score in raw_score.items():
        print(f"{dimension:15}: {score}")

    if config.TRANSACTIONS_PARQUET.exists():
        processed = spark.read.parquet(str(config.TRANSACTIONS_PARQUET))
        clean_score = calculate_trust_score(processed, cleaned["accounts"])
        print("\n===== DATA TRUST SCORE (processed) =====")
        for dimension, score in clean_score.items():
            print(f"{dimension:15}: {score}")

    stop_spark()


if __name__ == "__main__":
    main()

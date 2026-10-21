"""Standalone entrypoint to clean, validate, and load transactions."""

from __future__ import annotations

from etl import config
from etl.pipeline import annotate, clean, extract, split, write_parquet
from etl.spark_session import get_spark


def main() -> None:
    spark = get_spark("BankingETL-Process")

    raw = extract(spark)
    cleaned = clean(raw)
    annotated = annotate(cleaned["transactions"], cleaned["accounts"])
    processed, quarantine = split(annotated)

    config.ensure_directories()
    write_parquet(processed, config.TRANSACTIONS_PARQUET)
    write_parquet(quarantine, config.QUARANTINE_PARQUET)

    print("\n===== ETL RESULT =====")
    print("Total input records:", annotated.count())
    print("Processed records:", processed.count())
    print("Quarantined records:", quarantine.count())

    print("\n===== QUARANTINE REASONS =====")
    quarantine.groupBy("Quarantine_Reason").count().show(truncate=False)


if __name__ == "__main__":
    main()
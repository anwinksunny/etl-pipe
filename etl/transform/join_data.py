"""Standalone entrypoint to join transactions with accounts and customers."""

from __future__ import annotations

from etl import config
from etl.pipeline import annotate, clean, extract, split, unify, write_parquet
from etl.spark_session import get_spark


def main() -> None:
    spark = get_spark("BankingETL-Join")

    raw = extract(spark)
    cleaned = clean(raw)
    annotated = annotate(cleaned["transactions"], cleaned["accounts"])
    processed, _ = split(annotated)
    unified = unify(processed, cleaned["accounts"], cleaned["customers"])

    config.ensure_directories()
    write_parquet(unified, config.UNIFIED_PARQUET)

    print("\n===== UNIFIED DATASET =====")
    print("Rows:", unified.count())

    print("\n===== SCHEMA =====")
    unified.printSchema()

    print("\n===== SAMPLE RECORDS =====")
    unified.show(5, truncate=False)


if __name__ == "__main__":
    main()
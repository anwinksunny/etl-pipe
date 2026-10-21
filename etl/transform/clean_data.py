"""Standalone entrypoint to run the cleaning and type coercion stage."""

from __future__ import annotations

from etl.pipeline import clean, extract
from etl.spark_session import get_spark


def main() -> None:
    spark = get_spark("BankingETL-Clean")

    raw = extract(spark)
    cleaned = clean(raw)

    print("\n===== DATA TYPES AFTER CONVERSION =====")
    for name, df in cleaned.items():
        print(f"\n{name.upper()}")
        df.printSchema()


if __name__ == "__main__":
    main()
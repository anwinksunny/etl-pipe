"""Standalone entrypoint to validate raw data against the 10 data-quality rules."""

from __future__ import annotations

from etl.pipeline import annotate, clean, extract
from etl.spark_session import get_spark
from etl.validate.rules import RULES


def main() -> None:
    spark = get_spark("BankingETL-Validate")

    raw = extract(spark)
    cleaned = clean(raw)
    annotated = annotate(cleaned["transactions"], cleaned["accounts"])

    counts = (
        annotated.filter("Quarantine_Reason IS NOT NULL")
        .groupBy("Quarantine_Reason")
        .count()
        .collect()
    )
    breakdown = {row["Quarantine_Reason"]: row["count"] for row in counts}

    print("\n===== DATA QUALITY VALIDATION REPORT =====")
    print(f"Total Transactions: {annotated.count()}")
    total_quarantined = sum(breakdown.values())
    print(f"Quarantined Records: {total_quarantined}")

    print("\n===== RULE BREAKDOWN =====")
    for rule in RULES:
        count = breakdown.get(rule.reason, 0)
        print(f"[{rule.severity.upper():6}] {rule.reason:30} : {count} records")


if __name__ == "__main__":
    main()
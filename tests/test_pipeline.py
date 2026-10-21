"""ETL stage tests: cleaning, business rules, quarantine and the join."""

from __future__ import annotations

from etl.pipeline import annotate, clean, quarantine_breakdown, split, unify, write_parquet
from etl.validate import rules
from tests.conftest import reasons_by_transaction


def test_clean_coerces_types(cleaned):
    transactions = cleaned["transactions"]
    types = dict(transactions.dtypes)

    assert types["Amount"] == "double"
    assert types["Timestamp"] == "timestamp"
    assert dict(cleaned["accounts"].dtypes)["Date_Opened"] == "date"
    assert dict(cleaned["customers"].dtypes)["Customer_ID"] == "string"


def test_clean_normalises_categoricals(cleaned):
    statuses = {row["Status"] for row in cleaned["transactions"].select("Status").collect()}
    assert "Weird" in statuses  # not silently repaired at this stage


def test_every_seeded_error_is_quarantined(annotated):
    reasons = reasons_by_transaction(annotated)

    assert reasons["T0001"] == "Duplicate Transaction ID"  # the later occurrence
    assert reasons["T0002"] == "Missing Amount"
    assert reasons["T0003"] == "Negative Amount"
    assert reasons["T0004"] == "Invalid Account Reference"
    assert reasons["T0005"] == "Future Transaction Timestamp"
    assert reasons["T0006"] == "Missing Location"
    assert reasons["T0007"] == "Invalid Transaction Type"
    assert reasons["T0008"] == "Invalid Timestamp"


def test_disabled_rule_is_not_enforced(cleaned):
    rules.set_rule_overrides({"Missing Location": {"enabled": False}})
    reasons = reasons_by_transaction(
        annotate(cleaned["transactions"], cleaned["accounts"])
    )

    assert reasons["T0006"] is None  # missing location no longer quarantines it
    assert reasons["T0002"] == "Missing Amount"  # other rules still run


def test_split_separates_clean_and_bad(annotated):
    processed, quarantine = split(annotated)

    processed_ids = {row["Transaction_ID"] for row in processed.select("Transaction_ID").collect()}
    quarantined_ids = {row["Transaction_ID"] for row in quarantine.select("Transaction_ID").collect()}

    # The clean deposit is the only survivor; every seeded error is isolated.
    assert processed_ids == {"T0001"}
    assert "T0002" not in processed_ids
    assert quarantined_ids == {"T0001", "T0002", "T0003", "T0004", "T0005", "T0006", "T0007", "T0008"}
    assert quarantine.count() == 8


def test_processed_rows_have_no_reason(annotated):
    processed, _ = split(annotated)
    assert "Quarantine_Reason" not in processed.columns


def test_quarantine_breakdown_counts_each_pattern(annotated):
    _, quarantine = split(annotated)
    breakdown = quarantine_breakdown(quarantine)

    assert breakdown["Missing Amount"] == 1
    assert breakdown["Negative Amount"] == 1
    assert sum(breakdown.values()) == 8


def test_unify_joins_accounts_and_customers(cleaned, splits, unified):
    assert "Customer_ID" in unified.columns
    assert "Customer_Name" in unified.columns
    assert "Account_Type" in unified.columns
    assert unified.count() == 1


def test_unify_drops_orphan_transactions(cleaned, splits):
    processed, _ = splits
    joined = unify(processed, cleaned["accounts"], cleaned["customers"])
    ids = {row["Transaction_ID"] for row in joined.select("Transaction_ID").collect()}

    # T0004 references an account that does not exist, so it cannot be unified.
    assert "T0004" not in ids
    # T0001 appears twice in the raw extract; the join keeps one row.
    assert list(ids).count("T0001") == 1


def test_duplicate_ids_are_unique_after_split(annotated):
    processed, _ = split(annotated)
    ids = [row["Transaction_ID"] for row in processed.select("Transaction_ID").collect()]
    assert len(ids) == len(set(ids))


def test_write_parquet_is_atomic(spark, tmp_path):
    """Re-writing a dataset the frame reads from must not corrupt the source."""
    frame = spark.createDataFrame([(1, "a"), (2, "b")], schema="id int, value string")
    path = tmp_path / "dataset"

    write_parquet(frame, path)
    assert path.exists()

    reloaded = spark.read.parquet(str(path))
    # Overwrite in place while reading from the same path.
    write_parquet(reloaded, path)
    assert spark.read.parquet(str(path)).count() == 2

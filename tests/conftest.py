"""Shared test configuration.

Environment variables are set *before* any project module is imported so that
``etl.config`` picks up the isolated test paths (temporary SQLite database,
temporary document store, offline storage/LLM modes).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

TEST_TMP = Path(tempfile.mkdtemp(prefix="banking-etl-tests-"))

os.environ["STORAGE_OFFLINE"] = "1"
os.environ["SQLITE_PATH"] = str(TEST_TMP / "pipeline.db")
os.environ["DOCSTORE_PATH"] = str(TEST_TMP / "documents")
os.environ["MODEL_DIR"] = str(TEST_TMP / "models")
os.environ["CACHE_DIR"] = str(TEST_TMP / "cache")
os.environ["LLM_PROVIDER"] = "offline"
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_MODEL"] = ""
os.environ["LLM_BASE_URL"] = ""
os.environ["SPARK_MASTER"] = "local[2]"
os.environ["SPARK_LOG_LEVEL"] = "ERROR"
os.environ["ETL_SAMPLE_LIMIT"] = "0"

import pytest  # noqa: E402

from etl.pipeline import annotate, clean, split, unify  # noqa: E402
from etl.spark_session import get_spark, stop_spark  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rule_overrides():
    """Keep runtime rule edits from leaking between tests."""
    from etl.validate.rules import clear_rule_overrides

    clear_rule_overrides()
    yield
    clear_rule_overrides()


@pytest.fixture(scope="session")
def spark():
    """One local Spark session for the whole test run."""
    session = get_spark("BankingETL-Tests")
    yield session
    stop_spark()


def _rows(spark, rows, schema):
    return spark.createDataFrame(rows, schema=schema)


@pytest.fixture
def raw_customers(spark):
    schema = "Customer_ID string, Name string, City string, Phone_Number string"
    return _rows(
        spark,
        [
            ("C0001", "Anjali Nair", "Palakkad", "9473923459"),
            ("C0002", "Nikhil Suresh", "Kochi", "9929770014"),
        ],
        schema,
    )


@pytest.fixture
def raw_accounts(spark):
    schema = "Account_Number string, Customer_ID string, Account_Type string, Date_Opened string"
    return _rows(
        spark,
        [
            ("A000000001", "C0001", "Salary", "2025-05-03"),
            ("A000000002", "C0002", "Savings", "2024-12-15"),
        ],
        schema,
    )


@pytest.fixture
def raw_transactions(spark):
    """A transaction extract containing one instance of every seeded error."""
    schema = (
        "Transaction_ID string, Account_Number string, Amount string, Timestamp string, "
        "Transaction_Type string, Status string, Beneficiary_Account string, "
        "Merchant_Category string, Device_ID string, Location_City string"
    )
    rows = [
        # clean
        ("T0001", "A000000001", "1500.00", "2025-07-25 06:11:54", "Deposit", "Success", "A000000002", "Utilities", "D0001", "Kochi"),
        # missing amount
        ("T0002", "A000000001", None, "2025-07-25 07:11:54", "Withdrawal", "Success", "A000000002", "Shopping", "D0001", "Kochi"),
        # negative amount
        ("T0003", "A000000002", "-250.50", "2025-07-25 08:11:54", "Payment", "Failed", "A000000001", "Food", "D0002", "Kollam"),
        # invalid account reference
        ("T0004", "A999999999", "900.00", "2025-07-25 09:11:54", "Transfer", "Success", "A000000001", "Travel", "D0003", "Thrissur"),
        # future timestamp
        ("T0005", "A000000002", "75.00", "2999-01-01 00:00:00", "Deposit", "Success", "A000000001", "Grocery", "D0002", "Kollam"),
        # missing location
        ("T0006", "A000000001", "310.00", "2025-07-25 10:11:54", "Withdrawal", "Pending", "A000000002", "Fuel", "D0001", None),
        # duplicate of T0001 (later occurrence)
        ("T0001", "A000000001", "1500.00", "2025-07-26 06:11:54", "Deposit", "Success", "A000000002", "Utilities", "D0001", "Kochi"),
        # invalid categorical values
        ("T0007", "A000000002", "120.00", "2025-07-25 11:11:54", "Crypto", "Weird", "A000000001", "Shopping", "D0002", "Kollam"),
        # unparseable timestamp
        ("T0008", "A000000001", "55.00", "not-a-date", "Deposit", "Success", "A000000002", "Food", "D0001", "Kochi"),
    ]
    return _rows(spark, rows, schema)


@pytest.fixture
def cleaned(raw_customers, raw_accounts, raw_transactions):
    return clean(
        {
            "customers": raw_customers,
            "accounts": raw_accounts,
            "transactions": raw_transactions,
        }
    )


@pytest.fixture
def annotated(cleaned):
    return annotate(cleaned["transactions"], cleaned["accounts"])


@pytest.fixture
def splits(annotated):
    return split(annotated)


@pytest.fixture
def unified(cleaned, splits):
    processed, _ = splits
    return unify(processed, cleaned["accounts"], cleaned["customers"])


def reasons_by_transaction(frame) -> dict[str, str | None]:
    """Map Transaction_ID -> Quarantine_Reason for assertions."""
    return {row["Transaction_ID"]: row["Quarantine_Reason"] for row in frame.collect()}

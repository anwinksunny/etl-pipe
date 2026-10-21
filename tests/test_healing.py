"""Auto-Heal (self-healing) tests."""

from __future__ import annotations

import pytest

from ai_advisor import healing
from api import services
from etl import config
from etl.validate.rules import APPROVED_REPAIRS, RULES


def test_patch_script_generated_for_every_approved_repair():
    for rule in RULES:
        script = healing.patch_script(rule.reason)
        assert "Auto-generated repair patch" in script
        assert rule.repair in script


def test_unapproved_repair_is_refused():
    with pytest.raises(healing.UnapprovedRepairError):
        healing.patch_script("Make up a reason")


def test_plan_marks_unhealable_patterns():
    plan = healing.plan("batch-1", {"Invalid Account Reference": 5, "Negative Amount": 3})

    by_reason = {step["reason"]: step for step in plan}
    assert by_reason["Invalid Account Reference"]["auto_healable"] is False
    assert by_reason["Negative Amount"]["auto_healable"] is True
    # Unhealable work is sorted last so the operator sees it as manual follow-up.
    assert plan[-1]["reason"] == "Invalid Account Reference"


def test_heal_repairs_and_reports(cleaned, splits):
    processed, quarantine = splits

    combined, healed, remaining, report = healing.heal(
        processed, quarantine, accounts=cleaned["accounts"]
    )

    healed_rows = healed.collect()
    by_id = {row["Transaction_ID"]: row for row in healed_rows}

    # Negative amount becomes positive.
    assert by_id["T0003"]["Amount"] == pytest.approx(250.50)
    # Missing amount is imputed.
    assert by_id["T0002"]["Amount"] is not None
    # Missing location is filled with the sentinel.
    assert by_id["T0006"]["Location_City"] == "Unknown"
    # Categorical values are mapped onto the approved domain.
    assert by_id["T0007"]["Transaction_Type"] in {"Deposit", "Withdrawal", "Payment", "Transfer"}
    assert by_id["T0007"]["Status"] in {"Success", "Failed", "Pending", "Reversed", "Blocked"}

    # Duplicates are resolved by discarding the later copy.
    assert "T0001" not in by_id

    # The orphan account reference cannot be repaired automatically.
    refused = {outcome["reason"] for outcome in report["outcomes"] if outcome["status"] == "refused"}
    assert "Invalid Account Reference" in refused
    assert remaining.count() >= 1

    assert report["healed_records"] > 0
    assert combined.count() == processed.count() + len(healed_rows)


def test_heal_only_touches_requested_patterns(cleaned, splits):
    """Requesting one pattern must leave every other quarantined row untouched."""
    processed, quarantine = splits

    combined, healed, remaining, report = healing.heal(
        processed, quarantine, reasons=["Negative Amount"], accounts=cleaned["accounts"]
    )

    assert {outcome["reason"] for outcome in report["outcomes"]} == {"Negative Amount"}
    assert remaining.count() == quarantine.count() - report["healed_records"]
    assert healed.columns == processed.columns
    assert combined.columns == processed.columns


def test_all_approved_repairs_have_implementations():
    for repair in APPROVED_REPAIRS:
        assert repair in healing.REPAIR_OPERATIONS


def test_heal_selected_transaction_ids_only(cleaned, splits, spark, monkeypatch, tmp_path):
    """Selecting records must heal those rows and leave the rest in quarantine."""
    processed, quarantine = splits
    monkeypatch.setattr(config, "TRANSACTIONS_PARQUET", tmp_path / "processed")
    monkeypatch.setattr(config, "QUARANTINE_PARQUET", tmp_path / "quarantine")
    monkeypatch.setattr(config, "UNIFIED_PARQUET", tmp_path / "unified")

    report = services.run_heal_job(
        "job-selected-test",
        transaction_ids=["T0003", "T0006"],
        processed=processed,
        quarantine=quarantine,
        accounts=cleaned["accounts"],
        customers=cleaned["customers"],
        persist=False,
    )

    assert report["healed_records"] == 2
    assert {outcome["reason"] for outcome in report["outcomes"]} == {
        "Negative Amount",
        "Missing Location",
    }

    remaining = spark.read.parquet(str(config.QUARANTINE_PARQUET))
    remaining_ids = {row["Transaction_ID"] for row in remaining.collect()}
    assert "T0003" not in remaining_ids
    assert "T0006" not in remaining_ids
    assert "T0002" in remaining_ids

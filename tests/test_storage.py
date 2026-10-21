"""Storage layer tests (SQLite + JSON document store fallbacks)."""

from __future__ import annotations

from pathlib import Path

from storage import repository
from storage.doc_store import DocStore, get_doc_store
from storage.sql_store import get_sql_store


def test_store_uses_offline_fallbacks():
    assert get_sql_store().backend in {"sqlite", "postgres"}
    assert get_doc_store().backend in {"files", "mongodb"}


def test_settings_round_trip():
    updated = repository.update_settings({"fraud_threshold": 0.77})
    assert updated["fraud_threshold"] == "0.77"
    assert repository.get_settings()["fraud_threshold"] == "0.77"


def test_trust_score_history_records_each_stage():
    repository.save_trust_score("run-test", "processed", {"Overall": 97.5, "Completeness": 99.0, "Validity": 98.0, "Consistency": 97.0, "Uniqueness": 96.0, "Accuracy": 97.0})

    latest = repository.get_latest_trust_score("processed")
    assert latest["overall"] == 97.5

    history = repository.get_trust_score_history(limit=5)
    assert history and history[0]["stage"] in {"processed", "quarantine", "healed", "raw"}


def test_transactions_upsert_and_query():
    row = {
        "Transaction_ID": "TX-STORAGE-1",
        "Account_Number": "A000000001",
        "Amount": 1234.5,
        "Timestamp": "2025-07-25 06:11:54",
        "Transaction_Type": "Deposit",
        "Status": "Success",
        "Location_City": "Kochi",
        "Customer_Name": "Anjali Nair",
        "fraud_probability": 0.91,
        "fraud_flag": 1,
        "risk_band": "critical",
    }
    assert repository.store_transactions([row]) == 1

    found = repository.list_transactions(limit=10, search="TX-STORAGE-1")
    assert found and found[0]["Transaction_ID"] == "TX-STORAGE-1"
    assert found[0]["fraud_flag"] == 1

    # Upsert must update rather than duplicate.
    row["fraud_probability"] = 0.12
    repository.store_transactions([row])
    again = repository.list_transactions(limit=10, search="TX-STORAGE-1")
    assert len(again) == 1
    assert float(again[0]["fraud_probability"]) == 0.12

    fraud_only = repository.list_transactions(limit=10, fraud_only=True)
    assert all(record["fraud_flag"] == 1 for record in fraud_only)


def test_quarantine_lifecycle():
    repository.store_quarantine(
        [
            {"Transaction_ID": "TX-Q-1", "Account_Number": "A1", "Amount": -5.0, "Quarantine_Reason": "Negative Amount"},
            {"Transaction_ID": "TX-Q-2", "Account_Number": "A2", "Amount": None, "Quarantine_Reason": "Missing Amount"},
        ],
        run_id="run-test",
    )

    breakdown = {row["reason"]: row for row in repository.quarantine_breakdown()}
    assert breakdown["Negative Amount"]["total"] >= 1

    repository.mark_quarantine_repaired(["Negative Amount"], run_id="run-test")
    after = {row["reason"]: row for row in repository.quarantine_breakdown()}
    assert after["Negative Amount"]["repaired"] == after["Negative Amount"]["total"]

    pending = repository.list_quarantine(limit=100, include_repaired=False)
    assert all(row["repaired"] == 0 for row in pending)


def test_fraud_alerts_and_resolution():
    repository.save_fraud_alerts(
        [
            {
                "Transaction_ID": "TX-FRAUD-1",
                "Account_Number": "A1",
                "Amount": 90000.0,
                "fraud_probability": 0.93,
                "risk_band": "critical",
                "reasons": ["unusual night-time transaction"],
            }
        ]
    )

    alerts = repository.list_fraud_alerts(limit=10, min_probability=0.9)
    assert alerts and alerts[0]["Transaction_ID"] == "TX-FRAUD-1"

    repository.resolve_fraud_alert(alerts[0]["id"], "resolved")
    resolved = repository.list_fraud_alerts(limit=10, status="resolved")
    assert any(alert["Transaction_ID"] == "TX-FRAUD-1" for alert in resolved)

    summary = repository.fraud_alert_summary()
    assert summary["total"] >= 1


def test_heal_events_and_ai_reports_are_persisted():
    repository.store_heal_event(
        {
            "batch_id": "batch-test",
            "applied_at": "2026-01-01T00:00:00+00:00",
            "healed_records": 12,
            "refused_records": 3,
            "outcomes": [
                {"reason": "Negative Amount", "status": "healed", "records": 12, "repair_action": "abs_amount"}
            ],
        }
    )
    events = repository.list_heal_events(limit=5)
    assert events and events[0]["batch_id"] == "batch-test"

    report = {"report_id": "ai-report-test", "batch_id": "batch-test", "summary": "test", "issues": []}
    repository.save_ai_report(report)
    assert repository.get_ai_report("ai-report-test")["summary"] == "test"
    assert repository.list_ai_reports(limit=5)


def test_logs_are_written_to_the_document_store():
    repository.log_event("info", "unit-test entry", run_id="run-test")
    logs = repository.list_logs(limit=20)
    assert any(entry["message"] == "unit-test entry" for entry in logs)


def test_summary_has_every_dashboard_section():
    summary = repository.get_summary()
    for key in ("pipeline", "trust_score", "quarantine", "fraud", "storage", "quarantine_breakdown"):
        assert key in summary


def test_reads_survive_a_concurrent_reset(tmp_path, monkeypatch):
    """A restart deletes the JSONL files while the dashboard is still polling them.

    ``reset_all()`` unlinks each collection's file; ``_read_file`` used to check
    ``exists()`` and then read, so a delete landing in that window raised
    FileNotFoundError out of ``/api/summary`` as a plain-text 500.
    """
    store = DocStore(path=tmp_path, offline=True)
    store.insert("logs", {"message": "before the reset"})
    assert store.count("logs") == 1

    real_read_text = Path.read_text

    def racing_read_text(self, *args, **kwargs):
        # The reset's unlink wins the race and lands just before this read.
        if self.name.endswith(".jsonl") and self.exists():
            self.unlink()
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", racing_read_text)

    assert store.find("logs") == []
    assert store.count("logs") == 0


def test_clear_is_idempotent(tmp_path):
    """Clearing an already-cleared collection must not raise."""
    store = DocStore(path=tmp_path, offline=True)
    store.insert("logs", {"message": "x"})

    store.clear("logs")
    store.clear("logs")
    store.clear("never-created")

    assert store.count("logs") == 0

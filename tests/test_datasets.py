"""Dataset inspection, stage catalogue and pipeline-reset tests.

The uploads under ``data/raw`` are gitignored, so these tests never read them:
every test that touches the registry points it at tiny synthetic extracts. That
keeps CI deterministic and the suite fast.
"""

from __future__ import annotations

import pytest

from etl import config, datasets

TRANSACTIONS_HEADER = (
    "Transaction_ID,Account_Number,Amount,Timestamp,Transaction_Type,Status,"
    "Beneficiary_Account,Merchant_Category,Device_ID,Location_City"
)


@pytest.fixture
def tiny_raw(tmp_path, monkeypatch):
    """Point the dataset registry at small synthetic extracts."""
    (tmp_path / "customers.csv").write_text(
        "Customer_ID,Name,City,Phone_Number\n"
        "C0001,Anjali Nair,Palakkad,9473923459\n"
        "C0002,Nikhil Suresh,Kochi,9929770014\n",
        encoding="utf-8",
    )
    (tmp_path / "accounts.csv").write_text(
        "Account_Number,Customer_ID,Account_Type,Date_Opened\n"
        "A000000001,C0001,Salary,2025-05-03\n"
        "A000000002,C0002,Savings,2024-12-15\n",
        encoding="utf-8",
    )
    (tmp_path / "transactions.csv").write_text(
        f"{TRANSACTIONS_HEADER}\n"
        "T0001,A000000001,1500.00,2025-07-25 06:11:54,Deposit,Success,"
        "A000000002,Utilities,D0001,Kochi\n"
        "T0002,A000000001,,2025-07-25 07:11:54,Withdrawal,Success,"
        "A000000002,Shopping,D0001,\n"
        "T0003,A000000002,-250.50,2025-07-25 08:11:54,Payment,Failed,"
        "A000000001,Food,D0002,Kollam\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        config,
        "RAW_DATASETS",
        {name: {**entry, "path": tmp_path / f"{name}.csv"} for name, entry in config.RAW_DATASETS.items()},
    )
    datasets.clear_cache()
    yield tmp_path
    datasets.clear_cache()


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
def test_registry_declares_the_three_uploads():
    assert datasets.dataset_names() == ["customers", "accounts", "transactions"]
    for name in datasets.dataset_names():
        entry = config.RAW_DATASETS[name]
        assert entry["key"] and entry["label"] and entry["description"] and entry["role"]
        assert str(entry["path"]).endswith(".csv")


def test_unknown_dataset_raises():
    with pytest.raises(datasets.DatasetNotFound):
        datasets.profile("not-a-dataset")


# ---------------------------------------------------------------------------
# Profiling
# ---------------------------------------------------------------------------
def test_profile_reports_shape_and_preview(tiny_raw):
    payload = datasets.profile("transactions")

    assert payload["available"] is True
    assert payload["rows"] == 3
    assert payload["columns"] == 10
    assert payload["file"] == "transactions.csv"
    assert payload["key"] == "Transaction_ID"
    assert payload["size_bytes"] > 0
    assert payload["sampled"] is False
    assert [row["Transaction_ID"] for row in payload["preview"]] == ["T0001", "T0002", "T0003"]


def test_profile_infers_column_roles(tiny_raw):
    columns = {column["name"]: column for column in datasets.profile("transactions")["column_profile"]}

    assert columns["Amount"]["role"] == "numeric"
    assert columns["Timestamp"]["role"] == "datetime"
    assert columns["Transaction_ID"]["role"] == "identifier"
    assert columns["Device_ID"]["role"] == "identifier"
    assert columns["Status"]["role"] == "categorical"


def test_profile_surfaces_seeded_corruption(tiny_raw):
    """Empty cells and negative amounts are the whole point of the Datasets page."""
    columns = {column["name"]: column for column in datasets.profile("transactions")["column_profile"]}

    assert columns["Amount"]["nulls"] == 1
    assert columns["Amount"]["negative"] == 1
    assert columns["Amount"]["min"] == -250.5
    assert columns["Location_City"]["nulls"] == 1
    assert columns["Location_City"]["null_pct"] > 0


def test_phone_numbers_are_not_parsed_as_dates(tiny_raw):
    columns = {column["name"]: column for column in datasets.profile("customers")["column_profile"]}
    assert columns["Phone_Number"]["role"] == "identifier"


def test_missing_file_is_reported_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config,
        "RAW_DATASETS",
        {name: {**entry, "path": tmp_path / "gone.csv"} for name, entry in config.RAW_DATASETS.items()},
    )
    datasets.clear_cache()
    payload = datasets.profile("customers")

    assert payload["available"] is False
    assert payload["rows"] == 0
    assert "not found" in payload["message"]
    datasets.clear_cache()


def test_list_datasets_totals(tiny_raw):
    payload = datasets.list_datasets()

    assert payload["count"] == 3
    assert payload["total_rows"] == 2 + 2 + 3
    assert payload["total_bytes"] > 0
    assert payload["total_size_human"].endswith(("B", "KB", "MB", "GB"))


def test_preview_paginates_through_the_head(tiny_raw):
    first = datasets.preview("transactions", offset=0, limit=2)
    assert [row["Transaction_ID"] for row in first["items"]] == ["T0001", "T0002"]
    assert first["has_more"] is True
    assert first["total"] == 3
    assert first["columns"][0] == "Transaction_ID"

    second = datasets.preview("transactions", offset=2, limit=2)
    assert [row["Transaction_ID"] for row in second["items"]] == ["T0003"]
    assert second["has_more"] is False


def test_profile_cache_is_reused_until_the_file_changes(tiny_raw, monkeypatch):
    calls = {"count": 0}
    real_read = datasets._read

    def counting_read(*args, **kwargs):
        calls["count"] += 1
        return real_read(*args, **kwargs)

    monkeypatch.setattr(datasets, "_read", counting_read)

    assert datasets.profile("customers")["rows"] == 2
    assert calls["count"] == 1

    # Unchanged file: a cache hit must not re-read the CSV.
    assert datasets.profile("customers")["rows"] == 2
    assert calls["count"] == 1

    (tiny_raw / "customers.csv").write_text(
        "Customer_ID,Name,City,Phone_Number\nC0001,Anjali Nair,Palakkad,9473923459\n",
        encoding="utf-8",
    )
    refreshed = datasets.profile("customers")
    assert refreshed["rows"] == 1
    assert calls["count"] == 2


# ---------------------------------------------------------------------------
# Reset safety
# ---------------------------------------------------------------------------
def test_reset_outputs_only_removes_generated_paths(tmp_path, monkeypatch):
    generated = tmp_path / "transactions"
    generated.mkdir()
    (generated / "part-0000.parquet").write_text("x", encoding="utf-8")

    raw = tmp_path / "raw" / "transactions.csv"
    raw.parent.mkdir()
    raw.write_text("Transaction_ID\nT1\n", encoding="utf-8")

    monkeypatch.setattr(config, "TRANSACTIONS_PARQUET", generated)
    monkeypatch.setattr(config, "UNIFIED_PARQUET", tmp_path / "unified")
    monkeypatch.setattr(config, "QUARANTINE_PARQUET", tmp_path / "quarantine")
    monkeypatch.setattr(config, "REPAIRED_PARQUET", tmp_path / "repaired")

    removed = config.reset_outputs()

    assert len(removed) == 1
    assert not generated.exists()
    # The uploaded extract must survive a restart untouched.
    assert raw.exists()


def test_repository_reset_clears_derived_state_and_keeps_settings():
    from storage import repository

    repository.update_settings({"retention_days": 99})
    repository.store_transactions(
        [
            {
                "Transaction_ID": "TX-RESET-1",
                "Account_Number": "A1",
                "Amount": 10.0,
                "Timestamp": "2025-07-25 06:11:54",
                "Transaction_Type": "Deposit",
                "Status": "Success",
                "fraud_flag": 0,
            }
        ]
    )
    repository.store_quarantine(
        [{"Transaction_ID": "TX-RESET-Q", "Quarantine_Reason": "Negative Amount"}], run_id="run-reset"
    )
    repository.save_fraud_alerts(
        [
            {
                "Transaction_ID": "TX-RESET-F",
                "Account_Number": "A2",
                "Amount": 99.0,
                "fraud_probability": 0.95,
                "risk_band": "critical",
            }
        ]
    )
    repository.save_trust_score(
        "run-reset",
        "processed",
        {"Overall": 90.0, "Completeness": 90.0, "Validity": 90.0, "Consistency": 90.0, "Uniqueness": 90.0, "Accuracy": 90.0},
    )
    repository.log_event("info", "before-reset marker")

    result = repository.reset_all()

    assert repository.count_transactions() == 0
    assert repository.quarantine_breakdown() == []
    assert repository.list_fraud_alerts(limit=5) == []
    assert repository.get_trust_score_history(limit=5) == []

    # The reset clears the log, then writes its own audit entry about itself.
    messages = [entry["message"] for entry in repository.list_logs(limit=10)]
    assert "before-reset marker" not in messages
    assert "Pipeline reset" in messages

    assert result["settings_kept"] is True
    assert result["tables"]["transactions"] >= 1
    assert result["tables"]["quarantine_records"] >= 1

    # Preferences must survive a restart.
    assert repository.get_settings()["retention_days"] == "99"


# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------
@pytest.fixture
def client():
    fastapi = pytest.importorskip("fastapi")
    assert fastapi  # imported for the importorskip side effect
    from fastapi.testclient import TestClient

    from api.main import app

    with TestClient(app) as test_client:
        yield test_client


def test_dataset_endpoints_expose_the_registry(client, tiny_raw):
    listing = client.get("/api/datasets").json()
    assert listing["count"] == 3
    assert {item["name"] for item in listing["items"]} == {"customers", "accounts", "transactions"}
    assert listing["total_rows"] == 7

    detail = client.get("/api/datasets/transactions?limit=2").json()
    assert detail["columns"] == 10
    assert len(detail["preview"]) == 2
    assert detail["column_profile"]

    preview = client.get("/api/datasets/customers/preview?offset=0&limit=1").json()
    assert len(preview["items"]) == 1

    assert client.get("/api/datasets/nope").status_code == 404


def test_pipeline_stages_endpoint_describes_every_stage(client):
    payload = client.get("/api/pipeline/stages").json()
    keys = [stage["key"] for stage in payload["items"]]

    assert keys[0] == "extract"
    assert "trust-score" in keys
    assert "advisor" in keys and "storage" in keys
    assert payload["count"] == len(keys)
    for stage in payload["items"]:
        assert stage["label"] and stage["description"]
        assert isinstance(stage["ran"], bool)


def test_restart_is_refused_while_another_job_runs(client, monkeypatch):
    from api import services

    monkeypatch.setattr(
        services, "running_jobs", lambda: [{"job_id": "job-busy", "status": "running"}]
    )

    response = client.post("/api/pipeline/restart", json={"sample_limit": 100})

    assert response.status_code == 409
    assert "job-busy" in response.json()["detail"]


def test_job_payload_carries_a_stage_field(client):
    """The dashboard's live stage diagram reads ``stage`` off the job."""
    from api import services

    job_id = services._new_job("unit-test")
    job = services.get_job(job_id)

    assert job is not None
    assert "stage" in job
    assert job["stage"] is None
    assert job["progress"] == 0


def test_job_progress_tracks_each_stage_and_is_clamped(client):
    from api import services

    job_id = services._new_job("unit-test-progress")
    services._progress(job_id, "half way", stage="validate", progress=42.5)
    job = services.get_job(job_id)

    assert job["stage"] == "validate"
    assert job["progress"] == 42.5
    assert job["detail"] == "half way"

    services._progress(job_id, "too far", progress=150)
    assert services.get_job(job_id)["progress"] == 100.0

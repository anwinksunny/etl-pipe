"""High-level data access used by the ETL job, the ML scorer and the FastAPI app.

Keeping every read/write in one module means the API never talks to Spark or to
a raw driver directly, and the storage backend (PostgreSQL/MongoDB vs the local
fallbacks) stays an implementation detail.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Iterator

from etl.validate import rules as rule_catalogue

from .doc_store import get_doc_store
from .sql_store import dumps, get_sql_store

logger = logging.getLogger(__name__)

QUARANTINE_COLUMNS = (
    "id",
    "run_id",
    "Transaction_ID",
    "Account_Number",
    "Amount",
    "Quarantine_Reason",
    "severity",
    "repaired",
    "repaired_at",
    "payload",
)

TRANSACTION_COLUMNS = (
    "Transaction_ID",
    "Account_Number",
    "Amount",
    "Timestamp",
    "Transaction_Type",
    "Status",
    "Beneficiary_Account",
    "Merchant_Category",
    "Device_ID",
    "Location_City",
    "Customer_ID",
    "Customer_Name",
    "Account_Type",
    "fraud_probability",
    "fraud_flag",
    "risk_band",
    "ingested_at",
)

AI_REPORTS = "ai_reports"
PIPELINE_LOGS = "pipeline_logs"
HEAL_AUDIT = "heal_audit"

#: Every table a restart empties. ``settings`` is deliberately preserved so a
#: restart does not silently discard the operator's preferences.
RESET_TABLES = (
    "transactions",
    "quarantine_records",
    "fraud_alerts",
    "trust_scores",
    "heal_events",
    "pipeline_runs",
)

#: Documents cleared on a restart (AI reports, logs and the heal audit trail).
RESET_COLLECTIONS = (AI_REPORTS, PIPELINE_LOGS, HEAL_AUDIT)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_dict(record: Any) -> dict:
    """Normalise a Spark Row / dataclass / dict into a plain dict."""
    if isinstance(record, dict):
        return record
    if hasattr(record, "asDict"):
        return record.asDict()
    if hasattr(record, "to_dict"):
        return record.to_dict()
    if hasattr(record, "__dict__"):
        return dict(record.__dict__)
    return dict(record)


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


# ---------------------------------------------------------------------------
# Pipeline runs & trust score
# ---------------------------------------------------------------------------
def persist_pipeline_run(stats: Any) -> None:
    """Persist a :class:`etl.pipeline.PipelineStats` run and its trust scores."""
    payload = _to_dict(stats)
    store = get_sql_store()

    store.upsert(
        "pipeline_runs",
        "run_id",
        {
            "run_id": payload.get("run_id"),
            "started_at": payload.get("started_at"),
            "finished_at": payload.get("finished_at"),
            "duration_seconds": payload.get("duration_seconds"),
            "total_records": payload.get("total_records", 0),
            "processed_records": payload.get("processed_records", 0),
            "quarantined_records": payload.get("quarantined_records", 0),
            "repaired_records": payload.get("repaired_records", 0),
            "unified_records": payload.get("unified_records", 0),
            "trust_overall": (payload.get("trust_score") or {}).get("Overall"),
            "raw_trust_overall": (payload.get("raw_trust_score") or {}).get("Overall"),
            "spark_master": payload.get("spark_master"),
            "status": payload.get("status"),
            "error": payload.get("error") or "",
            "payload": dumps(payload),
        },
        [
            "finished_at",
            "duration_seconds",
            "total_records",
            "processed_records",
            "quarantined_records",
            "repaired_records",
            "unified_records",
            "trust_overall",
            "raw_trust_overall",
            "spark_master",
            "status",
            "error",
            "payload",
        ],
    )

    if payload.get("raw_trust_score"):
        save_trust_score(payload.get("run_id"), "raw", payload["raw_trust_score"])
    if payload.get("trust_score"):
        save_trust_score(payload.get("run_id"), "processed", payload["trust_score"])

    log_event(
        "info",
        "Pipeline run completed",
        run_id=payload.get("run_id"),
        status=payload.get("status"),
        quarantined=payload.get("quarantined_records"),
    )


def save_trust_score(run_id: str | None, stage: str, dimensions: dict) -> None:
    if not dimensions:
        return
    get_sql_store().execute(
        """
        INSERT INTO trust_scores
            (run_id, stage, completeness, validity, consistency, uniqueness, accuracy, overall, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            stage,
            float(dimensions.get("Completeness", 0.0)),
            float(dimensions.get("Validity", 0.0)),
            float(dimensions.get("Consistency", 0.0)),
            float(dimensions.get("Uniqueness", 0.0)),
            float(dimensions.get("Accuracy", 0.0)),
            float(dimensions.get("Overall", 0.0)),
            _utcnow(),
        ),
    )


def save_trust_scores(run_id: str | None, stages: dict[str, dict]) -> None:
    for stage, dimensions in stages.items():
        save_trust_score(run_id, stage, dimensions)


def get_trust_score_history(limit: int = 50) -> list[dict]:
    return get_sql_store().query(
        "SELECT * FROM trust_scores ORDER BY id DESC LIMIT ?", (limit,)
    )


def get_latest_trust_score(stage: str = "processed") -> dict | None:
    return get_sql_store().query_one(
        "SELECT * FROM trust_scores WHERE stage = ? ORDER BY id DESC LIMIT 1", (stage,)
    )


def get_pipeline_runs(limit: int = 20) -> list[dict]:
    return get_sql_store().query(
        "SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT ?", (limit,)
    )


def get_pipeline_run(run_id: str) -> dict | None:
    return get_sql_store().query_one(
        "SELECT * FROM pipeline_runs WHERE run_id = ?", (run_id,)
    )


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------
def _transaction_row(record: dict) -> tuple:
    record = _to_dict(record)
    return tuple(
        _scalar(record.get(column))
        if column != "ingested_at"
        else _scalar(record.get("ingested_at") or _utcnow())
        for column in TRANSACTION_COLUMNS
    )


def store_transactions(records: Iterable[Any]) -> int:
    """Upsert transactions (optionally already fraud-scored)."""
    rows = [_transaction_row(record) for record in records]
    if not rows:
        return 0
    placeholders = ", ".join("?" for _ in TRANSACTION_COLUMNS)
    assignments = ", ".join(
        f"{column} = excluded.{column}" if get_sql_store().backend == "sqlite"
        else f"{column} = EXCLUDED.{column}"
        for column in TRANSACTION_COLUMNS
        if column != "Transaction_ID"
    )
    sql = (
        f"INSERT INTO transactions ({', '.join(TRANSACTION_COLUMNS)}) VALUES ({placeholders}) "
        f"ON CONFLICT (Transaction_ID) DO UPDATE SET {assignments}"
    )
    return get_sql_store().execute_many(sql, rows)


def _transaction_filter(
    *,
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if account_number:
        clauses.append("Account_Number = ?")
        params.append(account_number)
    if transaction_type:
        clauses.append("Transaction_Type = ?")
        params.append(transaction_type)
    if status:
        clauses.append("Status = ?")
        params.append(status)
    if fraud_only:
        clauses.append("fraud_flag = 1")
    if search:
        clauses.append("(Transaction_ID LIKE ? OR Account_Number LIKE ? OR Customer_Name LIKE ?)")
        pattern = f"%{search}%"
        params.extend([pattern, pattern, pattern])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def _canonical(row: dict, columns: Iterable[str]) -> dict:
    """Restore the API's expected column casing.

    PostgreSQL folds unquoted identifiers to lower case, while SQLite preserves
    the schema's original case. Normalising here keeps both backends and the
    frontend/CSV contracts identical.
    """
    return {column: row.get(column, row.get(column.lower())) for column in columns}


def list_transactions(
    *,
    limit: int = 50,
    offset: int = 0,
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> list[dict]:
    where, params = _transaction_filter(
        account_number=account_number,
        transaction_type=transaction_type,
        status=status,
        fraud_only=fraud_only,
        search=search,
    )
    query_params = list(params)
    query_params.extend([limit, offset])
    rows = get_sql_store().query(
        f"SELECT * FROM transactions {where} ORDER BY Timestamp DESC LIMIT ? OFFSET ?",
        query_params,
    )
    return [_canonical(row, TRANSACTION_COLUMNS) for row in rows]


def iter_transactions(
    *,
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> Iterator[list[dict]]:
    """Yield every matching transaction in chunks for CSV streaming."""
    where, params = _transaction_filter(
        account_number=account_number,
        transaction_type=transaction_type,
        status=status,
        fraud_only=fraud_only,
        search=search,
    )
    for chunk in get_sql_store().stream(
        f"SELECT * FROM transactions {where} ORDER BY Timestamp DESC",
        params,
    ):
        yield [_canonical(row, TRANSACTION_COLUMNS) for row in chunk]


def count_transactions(
    *,
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> int:
    where, params = _transaction_filter(
        account_number=account_number,
        transaction_type=transaction_type,
        status=status,
        fraud_only=fraud_only,
        search=search,
    )
    row = get_sql_store().query_one(f"SELECT COUNT(*) AS total FROM transactions {where}", params)
    return int(row["total"]) if row else 0


# ---------------------------------------------------------------------------
# Quarantine
# ---------------------------------------------------------------------------
def store_quarantine(records: Iterable[Any], run_id: str | None = None) -> int:
    rows = []
    for record in records:
        record = _to_dict(record)
        rows.append(
            (
                run_id,
                _scalar(record.get("Transaction_ID")),
                _scalar(record.get("Account_Number")),
                _scalar(record.get("Amount")),
                _scalar(record.get("Quarantine_Reason")),
                _scalar(record.get("severity")),
                1 if record.get("repaired") else 0,
                _scalar(record.get("repaired_at")),
                dumps({k: _scalar(v) for k, v in record.items()}),
            )
        )
    if not rows:
        return 0
    return get_sql_store().execute_many(
        """
        INSERT INTO quarantine_records
            (run_id, Transaction_ID, Account_Number, Amount, Quarantine_Reason, severity, repaired, repaired_at, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def list_quarantine(
    *,
    limit: int = 50,
    offset: int = 0,
    reason: str | None = None,
    include_repaired: bool = True,
) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if reason:
        clauses.append("Quarantine_Reason = ?")
        params.append(reason)
    if not include_repaired:
        clauses.append("repaired = 0")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([limit, offset])
    rows = get_sql_store().query(
        f"SELECT * FROM quarantine_records {where} ORDER BY id DESC LIMIT ? OFFSET ?",
        params,
    )
    return [_canonical(row, QUARANTINE_COLUMNS) for row in rows]


def count_quarantine(
    *,
    reason: str | None = None,
    include_repaired: bool = True,
) -> int:
    clauses: list[str] = []
    params: list[Any] = []
    if reason:
        clauses.append("Quarantine_Reason = ?")
        params.append(reason)
    if not include_repaired:
        clauses.append("repaired = 0")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    row = get_sql_store().query_one(
        f"SELECT COUNT(*) AS total FROM quarantine_records {where}", params
    )
    return int(row["total"]) if row else 0


def quarantine_breakdown() -> list[dict]:
    return get_sql_store().query(
        """
        SELECT Quarantine_Reason AS reason,
               COUNT(*) AS total,
               SUM(CASE WHEN repaired = 1 THEN 1 ELSE 0 END) AS repaired
        FROM quarantine_records
        GROUP BY Quarantine_Reason
        ORDER BY total DESC
        """
    )


def mark_quarantine_repaired(reasons: Iterable[str], run_id: str | None = None) -> int:
    reasons = list(reasons)
    if not reasons:
        return 0
    placeholders = ", ".join("?" for _ in reasons)
    params: list[Any] = [_utcnow(), *reasons]
    sql = f"UPDATE quarantine_records SET repaired = 1, repaired_at = ? WHERE Quarantine_Reason IN ({placeholders})"
    if run_id:
        sql += " AND run_id = ?"
        params.append(run_id)
    get_sql_store().execute(sql, params)
    return len(reasons)


def clear_quarantine() -> None:
    get_sql_store().execute("DELETE FROM quarantine_records")


# ---------------------------------------------------------------------------
# Heal events
# ---------------------------------------------------------------------------
def store_heal_event(report: dict) -> None:
    store = get_sql_store()
    for outcome in report.get("outcomes", []):
        store.execute(
            """
            INSERT INTO heal_events (batch_id, reason, repair_action, records, status, applied_at, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.get("batch_id"),
                outcome.get("reason"),
                outcome.get("repair_action"),
                int(outcome.get("records", 0) or 0),
                outcome.get("status", "unknown"),
                report.get("applied_at") or _utcnow(),
                outcome.get("detail", ""),
            ),
        )
    get_doc_store().insert(
        HEAL_AUDIT,
        {
            "batch_id": report.get("batch_id"),
            "applied_at": report.get("applied_at") or _utcnow(),
            "healed_records": report.get("healed_records", 0),
            "refused_records": report.get("refused_records", 0),
            "outcomes": report.get("outcomes", []),
            "trust_score": report.get("trust_score", {}),
        },
    )
    log_event("info", "Auto-Heal executed", batch_id=report.get("batch_id"), healed=report.get("healed_records"))


def list_heal_events(limit: int = 50) -> list[dict]:
    return get_sql_store().query(
        "SELECT * FROM heal_events ORDER BY id DESC LIMIT ?", (limit,)
    )


# ---------------------------------------------------------------------------
# Fraud alerts
# ---------------------------------------------------------------------------
def save_fraud_alerts(records: Iterable[Any], limit: int | None = None) -> int:
    rows = []
    for record in records:
        record = _to_dict(record)
        rows.append(
            (
                _scalar(record.get("Transaction_ID")),
                _scalar(record.get("Account_Number")),
                _scalar(record.get("Amount")),
                _scalar(record.get("fraud_probability")),
                _scalar(record.get("risk_band")),
                dumps(record.get("reasons") or record.get("reasons_json") or []),
                record.get("status", "open"),
                _utcnow(),
                None,
            )
        )
    if limit:
        rows = rows[:limit]
    if not rows:
        return 0
    return get_sql_store().execute_many(
        """
        INSERT INTO fraud_alerts
            (Transaction_ID, Account_Number, Amount, fraud_probability, risk_band, reasons, status, created_at, reviewed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def list_fraud_alerts(*, limit: int = 50, status: str | None = None, min_probability: float = 0.0) -> list[dict]:
    clauses = ["fraud_probability >= ?"]
    params: list[Any] = [min_probability]
    if status:
        clauses.append("status = ?")
        params.append(status)
    params.append(limit)
    return get_sql_store().query(
        f"""
        SELECT * FROM fraud_alerts
        WHERE {' AND '.join(clauses)}
        ORDER BY fraud_probability DESC
        LIMIT ?
        """,
        params,
    )


def get_fraud_alert(alert_id: int) -> dict | None:
    return get_sql_store().query_one(
        "SELECT * FROM fraud_alerts WHERE id = ?", (alert_id,)
    )


def resolve_fraud_alert(alert_id: int, status: str = "resolved") -> bool:
    get_sql_store().execute(
        "UPDATE fraud_alerts SET status = ?, reviewed_at = ? WHERE id = ?",
        (status, _utcnow(), alert_id),
    )
    return True


def fraud_alert_summary() -> dict:
    row = get_sql_store().query_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_alerts,
               SUM(CASE WHEN risk_band = 'critical' AND status IN ('open', 'reviewing')
                        THEN 1 ELSE 0 END) AS critical_alerts,
               MAX(fraud_probability) AS max_probability
        FROM fraud_alerts
        """
    ) or {}
    return {
        "total": int(row.get("total") or 0),
        "open": int(row.get("open_alerts") or 0),
        "critical": int(row.get("critical_alerts") or 0),
        "max_probability": float(row.get("max_probability") or 0.0),
    }


# ---------------------------------------------------------------------------
# AI reports & logs (MongoDB)
# ---------------------------------------------------------------------------
def save_ai_report(report: dict) -> dict:
    get_doc_store().insert(AI_REPORTS, report)
    log_event("info", "AI ETL Advisor report generated", report_id=report.get("report_id"))
    return report


def list_ai_reports(limit: int = 20) -> list[dict]:
    return get_doc_store().find(AI_REPORTS, limit=limit)


def get_ai_report(report_id: str) -> dict | None:
    return get_doc_store().find_one(AI_REPORTS, "report_id", report_id)


def log_event(level: str, message: str, **meta: Any) -> dict:
    return get_doc_store().insert(
        PIPELINE_LOGS,
        {
            "level": level,
            "message": message,
            "created_at": _utcnow(),
            "meta": {key: _scalar(value) for key, value in meta.items()},
        },
    )


def list_logs(limit: int = 100, level: str | None = None) -> list[dict]:
    filters = {"level": level} if level else None
    return get_doc_store().find(PIPELINE_LOGS, filters=filters, limit=limit)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
DEFAULT_SETTINGS: dict[str, Any] = {
    "auto_heal_enabled": "true",
    "fraud_threshold": "0.5",
    "advisor_provider": "nvidia",
    "notify_on_critical": "true",
    "retention_days": "30",
}


def get_settings() -> dict[str, str]:
    rows = get_sql_store().query("SELECT key, value FROM settings")
    settings = dict(DEFAULT_SETTINGS)
    settings.update({row["key"]: row["value"] for row in rows})
    return settings


def update_settings(values: dict[str, Any]) -> dict[str, str]:
    store = get_sql_store()
    for key, value in values.items():
        if value is None:
            continue
        store.upsert(
            "settings",
            "key",
            {"key": str(key), "value": str(value), "updated_at": _utcnow()},
            ["value", "updated_at"],
        )
    log_event("info", "Settings updated", keys=",".join(values.keys()))
    return get_settings()


# ---------------------------------------------------------------------------
# Quarantine rule overrides
# ---------------------------------------------------------------------------
def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


def load_rule_overrides() -> dict[str, dict[str, Any]]:
    """Read persisted rule overrides from the store."""
    rows = get_sql_store().query("SELECT * FROM rule_overrides")
    overrides: dict[str, dict[str, Any]] = {}
    for row in rows:
        values: dict[str, Any] = {}
        if row.get("description") is not None:
            values["description"] = row["description"]
        if row.get("severity") is not None:
            values["severity"] = row["severity"]
        if row.get("auto_healable") is not None:
            values["auto_healable"] = _as_bool(row["auto_healable"])
        if row.get("enabled") is not None:
            values["enabled"] = _as_bool(row["enabled"])
        overrides[str(row["reason"])] = values
    return overrides


def list_rules() -> list[dict[str, Any]]:
    """Return every quarantine rule with persisted overrides applied."""
    rule_catalogue.set_rule_overrides(load_rule_overrides())
    return [rule_catalogue.rule_to_dict(rule) for rule in rule_catalogue.effective_rules()]


def update_rule(reason: str, values: dict[str, Any]) -> dict[str, Any]:
    """Persist editable fields for one rule and reload the runtime catalogue."""
    default = rule_catalogue.RULES_BY_REASON.get(reason)
    if default is None:
        raise KeyError(reason)

    current = rule_catalogue.rule_for(reason) or default
    description = str(values.get("description", current.description)).strip()
    if not description:
        raise ValueError("Rule description cannot be blank.")
    severity = str(values.get("severity", current.severity))
    if severity not in rule_catalogue.VALID_SEVERITIES:
        raise ValueError(f"Unknown severity: {severity}")
    auto_healable = bool(values.get("auto_healable", current.auto_healable))
    enabled = bool(values.get("enabled", current.enabled))

    store = get_sql_store()
    store.upsert(
        "rule_overrides",
        "reason",
        {
            "reason": reason,
            "description": description,
            "severity": severity,
            "auto_healable": int(auto_healable),
            "enabled": int(enabled),
            "updated_at": _utcnow(),
        },
        ["description", "severity", "auto_healable", "enabled", "updated_at"],
    )
    rule_catalogue.set_rule_overrides(load_rule_overrides())
    log_event("info", "Quarantine rule updated", reason=reason, enabled=enabled)
    return rule_catalogue.rule_to_dict(rule_catalogue.rule_for(reason) or default)


def clear_rule_override(reason: str) -> dict[str, Any]:
    """Delete an override so the rule returns to its shipped defaults."""
    default = rule_catalogue.RULES_BY_REASON.get(reason)
    if default is None:
        raise KeyError(reason)
    get_sql_store().execute("DELETE FROM rule_overrides WHERE reason = ?", [reason])
    rule_catalogue.set_rule_overrides(load_rule_overrides())
    log_event("info", "Quarantine rule reset", reason=reason)
    return rule_catalogue.rule_to_dict(rule_catalogue.rule_for(reason) or default)


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------
def get_summary() -> dict:
    store = get_sql_store()
    latest_run = store.query_one("SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT 1") or {}
    latest_raw = get_latest_trust_score("raw") or {}
    latest_clean = get_latest_trust_score("processed") or latest_raw
    headline_trust = latest_raw or latest_clean
    batch_trust = get_latest_trust_score("quarantine") or {}
    healed_trust = get_latest_trust_score("healed") or {}
    # A heal from an earlier run must not be shown as the result of the current
    # batch. Clear it when the recorded heal predates the latest pipeline run.
    latest_started = latest_run.get("started_at")
    if (
        healed_trust
        and latest_started
        and str(healed_trust.get("recorded_at") or "") < str(latest_started)
    ):
        healed_trust = {}
    quarantine = store.query_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN repaired = 0 THEN 1 ELSE 0 END) AS pending
        FROM quarantine_records
        """
    ) or {}
    alerting = fraud_alert_summary()

    return {
        "generated_at": _utcnow(),
        "storage": {
            "sql_backend": store.backend,
            "doc_backend": get_doc_store().backend,
        },
        "quarantine_breakdown": quarantine_breakdown(),
        "pipeline": {
            "run_id": latest_run.get("run_id"),
            "status": latest_run.get("status", "never-run"),
            "started_at": latest_run.get("started_at"),
            "duration_seconds": latest_run.get("duration_seconds"),
            "total_records": latest_run.get("total_records", 0),
            "processed_records": latest_run.get("processed_records", 0),
            "quarantined_records": latest_run.get("quarantined_records", 0),
            "unified_records": latest_run.get("unified_records", 0),
            "spark_master": latest_run.get("spark_master"),
        },
        "trust_score": {
            # The headline is the source-data score before cleaning. The
            # processed score stays available as ``clean_overall`` so the
            # dashboard can show what cleaning achieved without conflating it
            # with the input quality.
            "overall": headline_trust.get("overall", 0.0),
            "raw_overall": headline_trust.get("overall", 0.0),
            "clean_overall": latest_clean.get("overall", 0.0),
            "completeness": headline_trust.get("completeness", 0.0),
            "validity": headline_trust.get("validity", 0.0),
            "consistency": headline_trust.get("consistency", 0.0),
            "uniqueness": headline_trust.get("uniqueness", 0.0),
            "accuracy": headline_trust.get("accuracy", 0.0),
            "clean_completeness": latest_clean.get("completeness", 0.0),
            "clean_validity": latest_clean.get("validity", 0.0),
            "clean_consistency": latest_clean.get("consistency", 0.0),
            "clean_uniqueness": latest_clean.get("uniqueness", 0.0),
            "clean_accuracy": latest_clean.get("accuracy", 0.0),
            "recorded_at": headline_trust.get("recorded_at"),
            # Batch gauges power the Auto-Heal panel and the dashboard portrait
            # of the quarantined batch itself.
            "batch_overall": batch_trust.get("overall", 0.0),
            "healed_overall": healed_trust.get("overall", 0.0),
            "batch_recorded_at": batch_trust.get("recorded_at"),
            "batch_completeness": batch_trust.get("completeness", 0.0),
            "batch_validity": batch_trust.get("validity", 0.0),
            "batch_consistency": batch_trust.get("consistency", 0.0),
            "batch_uniqueness": batch_trust.get("uniqueness", 0.0),
            "batch_accuracy": batch_trust.get("accuracy", 0.0),
        },
        "quarantine": {
            "total": int(quarantine.get("total") or 0),
            "pending": int(quarantine.get("pending") or 0),
        },
        "fraud": alerting,
        "transactions_stored": count_transactions(),
        "ai_reports": get_doc_store().count(AI_REPORTS),
    }


def storage_health() -> dict:
    store = get_sql_store()
    return {
        "sql": {"backend": store.backend, "online": store.backend == "postgres"},
        "documents": get_doc_store().health(),
    }


# ---------------------------------------------------------------------------
# Reset (used by the "restart the pipeline" action)
# ---------------------------------------------------------------------------
def reset_all(*, keep_settings: bool = True, clear_documents: bool = True) -> dict:
    """Empty every derived table and collection so a run can start from zero.

    Only touches data the pipeline itself produced — the uploaded raw extracts and
    (by default) the operator's settings are never removed.
    """
    store = get_sql_store()
    tables = [table for table in RESET_TABLES if keep_settings or table != "settings"]

    cleared: dict[str, int] = {}
    for table in tables:
        try:
            row = store.query_one(f"SELECT COUNT(*) AS total FROM {table}") or {}
            store.execute(f"DELETE FROM {table}")
            cleared[table] = int(row.get("total") or 0)
        except Exception as exc:  # pragma: no cover - table may not exist yet
            logger.warning("Could not reset table %s: %s", table, exc)
            cleared[table] = 0

    documents: dict[str, int] = {}
    if clear_documents:
        doc_store = get_doc_store()
        for collection in RESET_COLLECTIONS:
            try:
                documents[collection] = doc_store.count(collection)
                doc_store.clear(collection)
            except Exception as exc:  # pragma: no cover
                logger.warning("Could not reset collection %s: %s", collection, exc)
                documents[collection] = 0

    log_event(
        "info",
        "Pipeline reset",
        tables=",".join(cleared),
        documents=",".join(documents),
    )
    return {"tables": cleared, "documents": documents, "settings_kept": keep_settings}

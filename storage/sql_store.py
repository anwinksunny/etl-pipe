"""Relational store: PostgreSQL in cluster mode, SQLite as the local fallback.

The two backends share one SQL dialect (``?`` placeholders) which is translated
for PostgreSQL. That keeps every caller database-agnostic.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from etl import config

logger = logging.getLogger(__name__)

SCHEMA: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS pipeline_runs (
        run_id            TEXT PRIMARY KEY,
        started_at        TEXT NOT NULL,
        finished_at       TEXT,
        duration_seconds  REAL,
        total_records     INTEGER DEFAULT 0,
        processed_records INTEGER DEFAULT 0,
        quarantined_records INTEGER DEFAULT 0,
        repaired_records  INTEGER DEFAULT 0,
        unified_records   INTEGER DEFAULT 0,
        trust_overall     REAL,
        raw_trust_overall REAL,
        spark_master      TEXT,
        status            TEXT,
        error             TEXT,
        payload           TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trust_scores (
        id           __PK__,
        run_id       TEXT,
        stage        TEXT NOT NULL,
        completeness REAL NOT NULL,
        validity     REAL NOT NULL,
        consistency  REAL NOT NULL,
        uniqueness   REAL NOT NULL,
        accuracy     REAL NOT NULL,
        overall      REAL NOT NULL,
        recorded_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS transactions (
        Transaction_ID     TEXT PRIMARY KEY,
        Account_Number     TEXT,
        Amount             DOUBLE PRECISION,
        Timestamp          TEXT,
        Transaction_Type   TEXT,
        Status             TEXT,
        Beneficiary_Account TEXT,
        Merchant_Category  TEXT,
        Device_ID          TEXT,
        Location_City      TEXT,
        Customer_ID        TEXT,
        Customer_Name      TEXT,
        Account_Type       TEXT,
        fraud_probability  DOUBLE PRECISION,
        fraud_flag         INTEGER DEFAULT 0,
        risk_band          TEXT,
        ingested_at        TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS quarantine_records (
        id             __PK__,
        run_id         TEXT,
        Transaction_ID TEXT,
        Account_Number TEXT,
        Amount         DOUBLE PRECISION,
        Quarantine_Reason TEXT NOT NULL,
        severity       TEXT,
        repaired       INTEGER DEFAULT 0,
        repaired_at    TEXT,
        payload        TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fraud_alerts (
        id                __PK__,
        Transaction_ID    TEXT,
        Account_Number    TEXT,
        Amount            DOUBLE PRECISION,
        fraud_probability REAL,
        risk_band         TEXT,
        reasons           TEXT,
        status            TEXT DEFAULT 'open',
        created_at        TEXT NOT NULL,
        reviewed_at       TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS heal_events (
        id            __PK__,
        batch_id      TEXT,
        reason        TEXT NOT NULL,
        repair_action TEXT,
        records       INTEGER DEFAULT 0,
        status        TEXT NOT NULL,
        applied_at    TEXT NOT NULL,
        detail        TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS settings (
        key        TEXT PRIMARY KEY,
        value      TEXT,
        updated_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rule_overrides (
        reason        TEXT PRIMARY KEY,
        description   TEXT,
        severity      TEXT,
        auto_healable INTEGER,
        enabled       INTEGER,
        updated_at    TEXT
    )
    """,
)

INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_trust_recorded ON trust_scores (recorded_at)",
    "CREATE INDEX IF NOT EXISTS idx_quarantine_reason ON quarantine_records (Quarantine_Reason)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_status ON fraud_alerts (status)",
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqlStore:
    """Thin database-agnostic wrapper (PostgreSQL preferred, SQLite fallback)."""

    def __init__(
        self,
        dsn: str | None = None,
        sqlite_path: Path | None = None,
        offline: bool | None = None,
    ) -> None:
        self.dsn = dsn or config.POSTGRES_DSN
        self.sqlite_path = Path(sqlite_path or config.SQLITE_PATH)
        self.offline = config.STORAGE_OFFLINE if offline is None else offline
        self.backend = "sqlite"
        self._lock = threading.Lock()

    # -- connection --------------------------------------------------------
    def connect(self):
        """Open a connection, preferring PostgreSQL unless offline/forced."""
        if not self.offline:
            try:
                try:
                    import psycopg  # type: ignore

                    connection = psycopg.connect(self.dsn, connect_timeout=3)
                    self.backend = "postgres"
                    return connection
                except ImportError:
                    import psycopg2  # type: ignore

                    connection = psycopg2.connect(self.dsn, connect_timeout=3)
                    self.backend = "postgres"
                    return connection
            except Exception as exc:
                logger.info("PostgreSQL unavailable (%s); using SQLite fallback.", exc)

        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.sqlite_path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        self.backend = "sqlite"
        return connection

    def _adapt(self, sql: str) -> str:
        """Translate the shared ``?``-dialect into the active backend's."""
        if self.backend == "postgres":
            return sql.replace("__PK__", "SERIAL PRIMARY KEY").replace("?", "%s")
        return sql.replace("__PK__", "INTEGER PRIMARY KEY AUTOINCREMENT")

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        with self._lock:
            connection = self.connect()
            try:
                adapted = self._adapt(sql)
                if self.backend == "sqlite":
                    # ``?`` with a single scalar works; keep behaviour uniform.
                    connection.execute(adapted, tuple(params or ()))
                else:
                    with connection.cursor() as cursor:
                        cursor.execute(adapted, tuple(params or ()))
                connection.commit()
            finally:
                connection.close()

    def execute_many(self, sql: str, rows: Iterable[Sequence[Any]]) -> int:
        rows = [tuple(row) for row in rows]
        if not rows:
            return 0
        with self._lock:
            connection = self.connect()
            try:
                adapted = self._adapt(sql)
                if self.backend == "sqlite":
                    connection.executemany(adapted, rows)
                else:
                    with connection.cursor() as cursor:
                        cursor.executemany(adapted, rows)
                connection.commit()
            finally:
                connection.close()
        return len(rows)

    def query(self, sql: str, params: Sequence[Any] | None = None) -> list[dict]:
        with self._lock:
            connection = self.connect()
            try:
                adapted = self._adapt(sql)
                if self.backend == "sqlite":
                    cursor = connection.execute(adapted, tuple(params or ()))
                    return [dict(row) for row in cursor.fetchall()]
                with connection.cursor() as cursor:
                    cursor.execute(adapted, tuple(params or ()))
                    columns = [column[0] for column in cursor.description or []]
                    return [dict(zip(columns, row)) for row in cursor.fetchall()]
            finally:
                connection.close()

    def query_one(self, sql: str, params: Sequence[Any] | None = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def stream(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
        *,
        chunk_size: int = 2_000,
    ):
        """Yield result rows in chunks without materialising the whole table.

        Exporting a million transactions must not build a million dictionaries in
        memory before the browser starts receiving bytes.
        """
        connection = self.connect()
        cursor = None
        try:
            adapted = self._adapt(sql)
            if self.backend == "sqlite":
                cursor = connection.execute(adapted, tuple(params or ()))
                columns = [column[0] for column in cursor.description or []]
            else:
                cursor = connection.cursor()
                cursor.execute(adapted, tuple(params or ()))
                columns = [column[0] for column in cursor.description or []]
            while True:
                rows = cursor.fetchmany(chunk_size)
                if not rows:
                    break
                yield [dict(zip(columns, row)) for row in rows]
        finally:
            if cursor is not None:
                cursor.close()
            connection.close()

    # -- schema ------------------------------------------------------------
    def init_schema(self) -> None:
        for statement in SCHEMA:
            self.execute(statement)
        for statement in INDEXES:
            try:
                self.execute(statement)
            except Exception:  # pragma: no cover - dialect-specific index syntax
                logger.debug("Skipping index DDL: %s", statement.split(" ON ")[-1])
        logger.info("Storage schema ready on %s", self.backend)

    # -- upsert helper -----------------------------------------------------
    def upsert(self, table: str, key: str, row: dict, update_columns: list[str]) -> None:
        columns = list(row.keys())
        placeholders = ", ".join("?" for _ in columns)
        assignments = ", ".join(f"{column} = ?" for column in update_columns)
        sql = (
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
            f"ON CONFLICT ({key}) DO UPDATE SET {assignments}"
        )
        values = [row[column] for column in columns] + [row[column] for column in update_columns]
        self.execute(sql, values)


_SQL_STORE: SqlStore | None = None


def get_sql_store(**kwargs) -> SqlStore:
    """Process-wide singleton (the API and the pipeline share one schema)."""
    global _SQL_STORE
    if _SQL_STORE is None:
        _SQL_STORE = SqlStore(**kwargs)
        _SQL_STORE.init_schema()
        _SQL_STORE.upsert(
            "settings",
            "key",
            {"key": "initialised_at", "value": _utcnow(), "updated_at": _utcnow()},
            ["value", "updated_at"],
        )
    return _SQL_STORE


def reset_sql_store() -> None:
    """Drop the cached singleton (tests / reconfiguration)."""
    global _SQL_STORE
    _SQL_STORE = None


def dumps(value: Any) -> str:
    """JSON-encode a payload for a TEXT column."""
    return json.dumps(value, default=str)

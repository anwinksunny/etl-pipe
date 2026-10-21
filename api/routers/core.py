"""Core endpoints: health, KPIs, stored transactions, logs and settings."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from api.manager import manager
from api.schemas import SettingsUpdate
from storage import repository

router = APIRouter(tags=["core"])


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "websocket_clients": manager.connection_count,
        **repository.storage_health(),
    }


@router.get("/api/summary")
def summary() -> dict:
    """Headline KPIs for the dashboard."""
    return repository.get_summary()


@router.get("/api/transactions")
def transactions(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> dict:
    filter_kwargs = {
        "account_number": account_number,
        "transaction_type": transaction_type,
        "status": status,
        "fraud_only": fraud_only,
        "search": search,
    }
    rows = repository.list_transactions(
        limit=limit,
        offset=offset,
        **filter_kwargs,
    )
    return {
        "items": rows,
        "count": len(rows),
        "total": repository.count_transactions(**filter_kwargs),
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/transactions/export")
def export_transactions(
    account_number: str | None = None,
    transaction_type: str | None = None,
    status: str | None = None,
    fraud_only: bool = False,
    search: str | None = None,
) -> StreamingResponse:
    """Stream the filtered transaction view as a CSV download."""
    columns = list(repository.TRANSACTION_COLUMNS)

    def rows():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        for chunk in repository.iter_transactions(
            account_number=account_number,
            transaction_type=transaction_type,
            status=status,
            fraud_only=fraud_only,
            search=search,
        ):
            for row in chunk:
                writer.writerow([row.get(column, "") for column in columns])
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        rows(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="transactions-{stamp}.csv"'},
    )


@router.get("/api/logs")
def logs(limit: int = Query(default=100, ge=1, le=500), level: str | None = None) -> dict:
    rows = repository.list_logs(limit=limit, level=level)
    return {"items": rows, "count": len(rows)}


@router.get("/api/events")
def events(limit: int = Query(default=25, ge=1, le=200)) -> dict:
    """Recent WebSocket events (useful when a client connects late)."""
    return {"items": manager.recent(limit)}


@router.get("/api/settings")
def get_settings() -> dict:
    return repository.get_settings()


@router.put("/api/settings")
def update_settings(payload: SettingsUpdate) -> dict:
    values = {key: value for key, value in payload.model_dump().items() if value is not None}
    if not values:
        return repository.get_settings()
    return repository.update_settings(values)

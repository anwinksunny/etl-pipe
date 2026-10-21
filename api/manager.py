"""Live event fan-out to the React dashboard.

The pipeline, the Auto-Heal engine and the fraud scorer all publish through this
manager, which is what makes the Trust Score gauge update in real time.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Tracks WebSocket clients and broadcasts JSON events to all of them."""

    def __init__(self) -> None:
        self._connections: set[Any] = set()
        self._history: list[dict] = []
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    def recent(self, limit: int = 25) -> list[dict]:
        return self._history[-limit:]

    async def connect(self, websocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)
        await self.send_personal(websocket, {"type": "connection", "status": "connected"})

    async def disconnect(self, websocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def send_personal(self, websocket, payload: dict) -> None:
        try:
            await websocket.send_text(json.dumps(payload, default=str))
        except Exception:  # pragma: no cover - client vanished
            await self.disconnect(websocket)

    async def broadcast(self, event_type: str, payload: dict) -> None:
        event = {
            "type": event_type,
            "sent_at": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        self._history.append(event)
        self._history = self._history[-200:]

        message = json.dumps(event, default=str)
        for websocket in list(self._connections):
            try:
                await websocket.send_text(message)
            except Exception:  # pragma: no cover - drop dead clients
                await self.disconnect(websocket)

    def broadcast_sync(self, event_type: str, payload: dict) -> None:
        """Publish from a worker thread (the ETL job is not async)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            loop.create_task(self.broadcast(event_type, payload))
        else:
            pending = self.broadcast(event_type, payload)
            try:
                asyncio.run(pending)
            except RuntimeError:  # pragma: no cover - no loop available
                logger.debug("Dropping event with no event loop: %s", event_type)


manager = ConnectionManager()


def manager_dependency() -> ConnectionManager:
    return manager

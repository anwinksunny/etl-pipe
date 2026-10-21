"""FastAPI application entry point.

Run it with::

    python -m api.main --reload --port 8000

or, without the reloader::

    uvicorn api.main:app --port 8000

Prefer the module entrypoint: it scopes the reloader to the source packages so the
parquet writes under ``data/`` cannot restart the server mid-run (see :func:`main`).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from etl import config

from .manager import manager
from .routers import core, datasets, fraud, pipeline, quality

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Banking ETL Data-Quality API",
        description=(
            "Backend for the end-to-end ETL pipeline: pipeline control, quarantine "
            "inspection, AI ETL Advisor reports, Data Trust Score history and "
            "one-click Auto-Heal execution."
        ),
        version="0.6.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(core.router)
    app.include_router(datasets.router)
    app.include_router(pipeline.router)
    app.include_router(pipeline.jobs_router)
    app.include_router(quality.router)
    app.include_router(fraud.router)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Answer with JSON instead of FastAPI's plain-text 500.

        The default plain-text body carries no ``detail`` field, so the React client
        can only report the opaque "Request failed with status code 500". Returning
        the exception type and message makes a failure diagnosable from the page.
        """
        logger.exception("Unhandled error handling %s %s", request.method, request.url.path)
        message = str(exc) or type(exc).__name__
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"{type(exc).__name__}: {message}",
                "path": request.url.path,
            },
        )

    @app.get("/", tags=["core"])
    def root() -> dict:
        return {
            "service": "banking-etl-api",
            "version": app.version,
            "docs": "/docs",
            "health": "/health",
        }

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        """Push live pipeline, heal and fraud events to the dashboard."""
        await manager.connect(websocket)
        try:
            # Replay a little history so a late client still renders a timeline.
            for event in manager.recent(limit=10):
                await manager.send_personal(websocket, event)
            while True:
                # The dashboard does not need to send us anything, but reading
                # keeps the socket open and lets us detect disconnects.
                await websocket.receive_text()
        except WebSocketDisconnect:
            await manager.disconnect(websocket)
        except Exception:  # pragma: no cover - defensive
            await manager.disconnect(websocket)

    return app


app = create_app()


#: Packages worth watching for code changes.
RELOAD_PACKAGES = ("api", "etl", "ai_advisor", "ml", "storage")


def main() -> None:
    """Run the API, optionally with a reloader that ignores generated data.

    ``--reload`` on its own is a trap for this project: the pipeline writes parquet
    output under ``data/``, and the default reloader treats those writes as changes
    and restarts the worker. That kills the in-flight job, because the ETL runs on a
    thread inside this very process. Scoping the watch list to the source packages
    keeps hot-reload for code while making runs and restarts safe.
    """
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Run the banking ETL API.")
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Reload on code changes (data/ is excluded, so pipeline runs are safe).",
    )
    parser.add_argument("--host", default=config.API_HOST, help="Bind address (default: %(default)s).")
    parser.add_argument(
        "--port", type=int, default=config.API_PORT, help="Port (default: %(default)s)."
    )
    args = parser.parse_args()

    reload_dirs = [
        str(config.PROJECT_ROOT / package)
        for package in RELOAD_PACKAGES
        if (config.PROJECT_ROOT / package).is_dir()
    ]

    uvicorn.run(
        "api.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        reload_dirs=reload_dirs,
        reload_excludes=["data/*", "frontend/*", "reference site/*", "*.log"],
    )


if __name__ == "__main__":
    main()

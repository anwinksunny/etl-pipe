"""Document store: MongoDB for AI reports / logs, JSON files as the fallback.

Collections used by the project:

* ``ai_reports``    - full AI ETL Advisor reports per quarantine batch
* ``pipeline_logs`` - structured execution log lines
* ``heal_events``   - audit trail of every Auto-Heal execution
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any

from etl import config

logger = logging.getLogger(__name__)


def _json_default(value: Any):
    return str(value)


class DocStore:
    """Minimal document-store interface shared by MongoDB and the file fallback."""

    def __init__(
        self,
        uri: str | None = None,
        database: str | None = None,
        path: Path | None = None,
        offline: bool | None = None,
    ) -> None:
        self.uri = uri or config.MONGO_URI
        self.database = database or config.MONGO_DB
        self.path = Path(path or config.DOCSTORE_PATH)
        self.offline = config.STORAGE_OFFLINE if offline is None else offline
        self.backend = "files"
        self._client = None
        self._db = None
        self._attempted = False
        self._lock = threading.Lock()

    # -- backend wiring ----------------------------------------------------
    def connect(self) -> None:
        """Try MongoDB once; fall back to the JSON document store."""
        if self._db is not None:
            return

        if self.offline:
            self.backend = "files"
            return

        if self._attempted:
            return
        self._attempted = True

        try:
            from pymongo import MongoClient

            client = MongoClient(self.uri, serverSelectionTimeoutMS=2000)
            client.admin.command("ping")
            self._client = client
            self._db = client[self.database]
            self.backend = "mongodb"
            logger.info("Connected to MongoDB database %s", self.database)
            return
        except Exception as exc:
            logger.info("MongoDB unavailable (%s); using JSON document store.", exc)
            self.backend = "files"

    # -- file helpers ------------------------------------------------------
    def _file(self, collection: str) -> Path:
        self.path.mkdir(parents=True, exist_ok=True)
        return self.path / f"{collection}.jsonl"

    def _read_file(self, collection: str) -> list[dict]:
        file = self._file(collection)
        try:
            text = file.read_text(encoding="utf-8")
        except (FileNotFoundError, IsADirectoryError):
            # A concurrent ``clear()`` (or ``repository.reset_all()``) deleted the
            # collection between the last write and this read. An empty collection
            # is the correct answer, and it must never surface as a 500.
            return []
        except OSError as exc:  # pragma: no cover - transient filesystem error
            logger.warning("Could not read collection %s: %s", collection, exc)
            return []

        documents: list[dict] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                documents.append(json.loads(line))
            except json.JSONDecodeError:  # pragma: no cover - skip corrupt line
                continue
        return documents

    # -- public API --------------------------------------------------------
    def insert(self, collection: str, document: dict) -> dict:
        document = {"_id": document.get("_id") or uuid.uuid4().hex, **document}
        self.connect()
        if self.backend == "mongodb":
            self._db[collection].insert_one({k: v for k, v in document.items() if k != "_id"} | {"_id": document["_id"]})
            return document

        with self._lock:
            with self._file(collection).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(document, default=_json_default) + "\n")
        return document

    def insert_many(self, collection: str, documents: list[dict]) -> int:
        return sum(1 for document in documents if self.insert(collection, document))

    def find(
        self,
        collection: str,
        *,
        filters: dict | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> list[dict]:
        self.connect()
        if self.backend == "mongodb":
            cursor = self._db[collection].find(filters or {})
            documents = list(cursor)
            for document in documents:
                document["_id"] = str(document["_id"])
        else:
            documents = self._read_file(collection)
            if filters:
                documents = [
                    document
                    for document in documents
                    if all(document.get(key) == value for key, value in filters.items())
                ]

        documents.sort(key=lambda document: document.get("generated_at") or document.get("created_at") or "", reverse=newest_first)
        return documents[:limit] if limit else documents

    def find_one(self, collection: str, key: str, value: Any) -> dict | None:
        matches = self.find(collection, filters={key: value}, limit=1)
        return matches[0] if matches else None

    def count(self, collection: str) -> int:
        self.connect()
        if self.backend == "mongodb":
            return self._db[collection].count_documents({})
        return len(self._read_file(collection))

    def clear(self, collection: str) -> None:
        self.connect()
        if self.backend == "mongodb":
            self._db[collection].delete_many({})
            return
        with self._lock:
            file = self._file(collection)
            # ``missing_ok`` keeps a reset idempotent when two clears race.
            file.unlink(missing_ok=True)

    def health(self) -> dict:
        self.connect()
        return {"backend": self.backend, "database": self.database}


_DOC_STORE: DocStore | None = None


def get_doc_store(**kwargs) -> DocStore:
    global _DOC_STORE
    if _DOC_STORE is None:
        _DOC_STORE = DocStore(**kwargs)
        _DOC_STORE.connect()
    return _DOC_STORE


def reset_doc_store() -> None:
    global _DOC_STORE
    _DOC_STORE = None

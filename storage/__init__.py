"""Polyglot persistence layer.

* PostgreSQL  - structured ACID ledger (transactions, accounts, risk scores, runs)
* MongoDB     - schemaless documents (AI reports, pipeline logs, raw quarantine)

Both have an offline fallback (SQLite / JSON documents) so the project runs on a
single laptop when the database services are not available. The fallback is what
the test-suite and the CI job use.
"""

from .doc_store import DocStore, get_doc_store
from .sql_store import SqlStore, get_sql_store

__all__ = ["SqlStore", "DocStore", "get_sql_store", "get_doc_store"]

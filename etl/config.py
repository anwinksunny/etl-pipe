"""Central configuration for the ETL pipeline.

All tunables can be overridden with environment variables (a local ``.env``
file is loaded automatically if present).
"""

from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv missing is not fatal
    pass


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _path(env_key: str, default: str) -> Path:
    value = os.getenv(env_key, default)
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return candidate


# ---------------------------------------------------------------------------
# Data locations
# ---------------------------------------------------------------------------
RAW_DIR = _path("DATA_RAW_DIR", "data/raw")
PROCESSED_DIR = _path("DATA_PROCESSED_DIR", "data/processed")
QUARANTINE_DIR = _path("DATA_QUARANTINE_DIR", "data/quarantine")
WAREHOUSE_DIR = _path("DATA_WAREHOUSE_DIR", "data/warehouse")

CUSTOMERS_CSV = RAW_DIR / "customers.csv"
ACCOUNTS_CSV = RAW_DIR / "accounts.csv"
TRANSACTIONS_CSV = RAW_DIR / "transactions.csv"

#: The uploaded source extracts. Declared once so the ETL stages, the API and the
#: dashboard's Datasets page all describe the same three files.
RAW_DATASETS: dict[str, dict[str, object]] = {
    "customers": {
        "label": "Customers",
        "path": CUSTOMERS_CSV,
        "key": "Customer_ID",
        "description": "Customer master data: name, city and contact phone number.",
        "role": "Dimension — joined onto transactions for the customer name.",
    },
    "accounts": {
        "label": "Accounts",
        "path": ACCOUNTS_CSV,
        "key": "Account_Number",
        "description": "Bank account register with the owning customer and account type.",
        "role": "Dimension — used to validate account references and enrich rows.",
    },
    "transactions": {
        "label": "Transactions",
        "path": TRANSACTIONS_CSV,
        "key": "Transaction_ID",
        "description": "The fact table: one row per banking transaction with amount, timestamp and channel.",
        "role": "Fact — the grain every business rule and the fraud model operate on.",
    },
}

TRANSACTIONS_PARQUET = PROCESSED_DIR / "transactions"
UNIFIED_PARQUET = PROCESSED_DIR / "unified_transactions"
QUARANTINE_PARQUET = QUARANTINE_DIR / "transactions"
REPAIRED_PARQUET = PROCESSED_DIR / "repaired_transactions"

#: Every artefact the pipeline writes. ``reset_outputs`` removes exactly these.
def artifact_paths() -> list[Path]:
    return [
        TRANSACTIONS_PARQUET,
        UNIFIED_PARQUET,
        QUARANTINE_PARQUET,
        REPAIRED_PARQUET,
    ]


def reset_outputs() -> list[str]:
    """Delete every generated parquet directory so the next run starts clean.

    Only ever touches :func:`artifact_paths`, never the raw extracts, so a
    "restart the pipeline" action cannot destroy the uploaded datasets.
    """
    import shutil

    removed: list[str] = []
    for path in artifact_paths():
        if not path.exists():
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)  # type: ignore[call-arg]
        try:
            removed.append(str(path.relative_to(PROJECT_ROOT)))
        except ValueError:  # a path overridden outside the project (tests)
            removed.append(str(path))
    return removed

# Local fallback stores (used when PostgreSQL / MongoDB are unreachable)
SQLITE_PATH = _path("SQLITE_PATH", "data/warehouse/pipeline.db")
DOCSTORE_PATH = _path("DOCSTORE_PATH", "data/warehouse/documents")
MODEL_DIR = _path("MODEL_DIR", "data/models")
CACHE_DIR = _path("CACHE_DIR", "data/cache")

# ---------------------------------------------------------------------------
# Spark
# ---------------------------------------------------------------------------
def _local_ip() -> str:
    """Return the address of the active network interface.

    The development laptops move between Wi-Fi networks, so hard-coding a DHCP
    address in ``.env`` breaks Spark after every lease change. ``auto`` resolves
    at process start instead; explicit hostnames/IPs are left untouched for the
    four-laptop Tailscale deployment.
    """
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _resolve_host(value: str) -> str:
    return _local_ip() if value.strip().lower() in {"", "auto"} else value.strip()


SPARK_APP_NAME = os.getenv("SPARK_APP_NAME", "BankingETL")
SPARK_MASTER = os.getenv("SPARK_MASTER", "local[*]")
if SPARK_MASTER.startswith("spark://"):
    _master = SPARK_MASTER[len("spark://"):]
    _host, _, _port = _master.partition(":")
    if _host.strip().lower() == "auto":
        SPARK_MASTER = f"spark://{_local_ip()}:{_port or '7077'}"
SPARK_DRIVER_HOST = _resolve_host(os.getenv("SPARK_DRIVER_HOST", "auto"))
SPARK_SHUFFLE_PARTITIONS = os.getenv("SPARK_SHUFFLE_PARTITIONS", "8")
SPARK_DRIVER_MEMORY = os.getenv("SPARK_DRIVER_MEMORY", "4g")
# Only used in cluster mode (``spark://...``): the memory/cores granted to each
# executor launched by a standalone worker.
SPARK_EXECUTOR_MEMORY = os.getenv("SPARK_EXECUTOR_MEMORY", "1024m")
SPARK_EXECUTOR_CORES = os.getenv("SPARK_EXECUTOR_CORES", "2")
# Interpreter used on the worker machines. Empty means each worker uses the
# PYSPARK_PYTHON exported when scripts/spark-cluster.sh launched it, which is
# what allows different venv paths per laptop. Set this only to force one
# absolute path that exists on every worker.
SPARK_EXECUTOR_PYTHON = os.getenv("SPARK_EXECUTOR_PYTHON", "")
# Package the ETL modules into a zip and ship them to executors. This lets
# workers run the job without a checkout at the same absolute path.
SPARK_SHIP_CODE = os.getenv("SPARK_SHIP_CODE", "1").lower() in {"1", "true", "yes"}
SPARK_LOG_LEVEL = os.getenv("SPARK_LOG_LEVEL", "WARN")

# Development convenience: limit how many transaction rows are read.
# 0 / unset means "read everything".
SAMPLE_LIMIT = int(os.getenv("ETL_SAMPLE_LIMIT", "0"))

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
POSTGRES_DSN = os.getenv(
    "POSTGRES_DSN",
    os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/banking_etl"),
)
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "banking_etl")
# When true we never attempt a network connection to PostgreSQL/MongoDB.
STORAGE_OFFLINE = os.getenv("STORAGE_OFFLINE", "1").lower() in {"1", "true", "yes"}

# ---------------------------------------------------------------------------
# AI ETL Advisor / LLM
# ---------------------------------------------------------------------------
# nvidia | openai | gemini | offline  (see llm_client.DEFAULT_MODELS / DEFAULT_BASE_URLS)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "nvidia").lower()
LLM_API_KEY = os.getenv("LLM_API_KEY", os.getenv("OPENAI_API_KEY", ""))
# Empty means "use the provider's default" (resolved by :mod:`ai_advisor.llm_client`).
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")
# Read timeout for the advisor LLM call; connect/write/pool are much shorter.
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "120"))
# The advisor is only invoked on quarantined batches; sampling keeps token use low.
ADVISOR_SAMPLE_SIZE = int(os.getenv("ADVISOR_SAMPLE_SIZE", "20"))
ADVISOR_CACHE_ENABLED = os.getenv("ADVISOR_CACHE_ENABLED", "1").lower() in {"1", "true", "yes"}
# Cap on generated tokens keeps flaky providers from hanging on long reports.
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "2000"))
# Transient 5xx / read-timeouts are retried this many extra times (backoff).
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))

# ---------------------------------------------------------------------------
# Machine learning
# ---------------------------------------------------------------------------
FRAUD_MODEL = os.getenv("FRAUD_MODEL", "random_forest")  # random_forest | xgboost
FRAUD_DECISION_THRESHOLD = float(os.getenv("FRAUD_DECISION_THRESHOLD", "0.5"))
FRAUD_TEST_SIZE = float(os.getenv("FRAUD_TEST_SIZE", "0.2"))

# ---------------------------------------------------------------------------
# API / dashboard
# ---------------------------------------------------------------------------
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "8000"))
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]


def ensure_directories() -> None:
    """Create every output directory the pipeline writes to."""
    for directory in (
        PROCESSED_DIR,
        QUARANTINE_DIR,
        WAREHOUSE_DIR,
        DOCSTORE_PATH,
        MODEL_DIR,
        CACHE_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)

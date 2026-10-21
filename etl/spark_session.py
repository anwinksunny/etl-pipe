"""Shared SparkSession factory for every pipeline stage."""

from __future__ import annotations

import atexit
import os
import sys

from . import config

_SESSION = None
_CODE_ARCHIVE: str | None = None


def _cleanup_code_archive() -> None:
    global _CODE_ARCHIVE
    if _CODE_ARCHIVE:
        try:
            os.unlink(_CODE_ARCHIVE)
        except OSError:
            pass
        _CODE_ARCHIVE = None


atexit.register(_cleanup_code_archive)


def _ship_project_code() -> str:
    """Zip the importable project packages so executors can import them.

    A remote worker does not necessarily have this checkout at the same path.
    Shipping the Python packages through Spark removes that requirement; only
    the third-party dependencies (PySpark, pandas, scikit-learn, ...) must be
    installed on every worker.
    """
    global _CODE_ARCHIVE
    if _CODE_ARCHIVE and os.path.exists(_CODE_ARCHIVE):
        return _CODE_ARCHIVE

    import tempfile
    import zipfile

    packages = ["etl", "ai_advisor", "ml", "storage"]
    handle = tempfile.NamedTemporaryFile(prefix="banking-etl-code-", suffix=".zip", delete=False)
    handle.close()
    root = config.PROJECT_ROOT
    with zipfile.ZipFile(handle.name, "w", zipfile.ZIP_DEFLATED) as archive:
        for package in packages:
            package_dir = root / package
            if not package_dir.is_dir():
                continue
            for path in package_dir.rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                archive.write(path, path.relative_to(root))
    _CODE_ARCHIVE = handle.name
    return _CODE_ARCHIVE


def get_spark(app_name: str | None = None):
    """Return a SparkSession configured for the standalone/local cluster.

    ``SPARK_MASTER`` defaults to ``local[*]`` (the single-laptop fallback listed
    in the proposal's risk-mitigation table). Setting
    ``SPARK_MASTER=spark://<master>:7077`` switches the same code to the 4-node
    Tailscale cluster without any other change.
    """
    global _SESSION
    if _SESSION is not None:
        return _SESSION

    # Spark requires JAVA_HOME inside the venv on some Linux distros.
    if not os.getenv("JAVA_HOME"):
        for candidate in ("/usr/lib/jvm/java-17-openjdk-amd64", "/usr/lib/jvm/default-java"):
            if os.path.isdir(candidate):
                os.environ["JAVA_HOME"] = candidate
                break

    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName(app_name or config.SPARK_APP_NAME)
        .master(config.SPARK_MASTER)
        .config("spark.sql.shuffle.partitions", config.SPARK_SHUFFLE_PARTITIONS)
        .config("spark.sql.adaptive.enabled", "true")
        # A data-cleaning job must never die on malformed input: ANSI mode would
        # make an unparseable amount/date raise instead of yielding NULL, which
        # is exactly the behaviour the quarantine stage exists to avoid.
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.driver.memory", config.SPARK_DRIVER_MEMORY)
        # Keep the exact representation of doubles/timezones stable for tests.
        .config("spark.sql.session.timeZone", "UTC")
    )

    # Only pin the driver host when we are actually running a cluster.
    if not config.SPARK_MASTER.startswith("local"):
        driver_host = config.SPARK_DRIVER_HOST
        builder = (
            builder.config("spark.driver.host", driver_host)
            # Advertise and bind to the same interface. Without this Spark falls
            # back to the hostname, which can still resolve to an old DHCP lease.
            .config("spark.driver.bindAddress", driver_host)
            .config("spark.executor.memory", str(config.SPARK_EXECUTOR_MEMORY))
            .config("spark.executor.cores", str(config.SPARK_EXECUTOR_CORES))
            .config("spark.pyspark.driver.python", sys.executable)
            # Fallback for workers that do have the checkout at the same path;
            # the shipped zip below is what makes a different path work.
            .config("spark.executorEnv.PYTHONPATH", str(config.PROJECT_ROOT))
        )
        # Without an explicit override every worker uses the PYSPARK_PYTHON
        # exported when scripts/spark-cluster.sh launched it, so laptops may
        # keep their venvs at different absolute paths.
        if config.SPARK_EXECUTOR_PYTHON:
            builder = (
                builder.config("spark.pyspark.python", config.SPARK_EXECUTOR_PYTHON)
                .config("spark.executorEnv.PYSPARK_PYTHON", config.SPARK_EXECUTOR_PYTHON)
            )
        if config.SPARK_SHIP_CODE:
            builder = builder.config("spark.submit.pyFiles", _ship_project_code())

    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel(config.SPARK_LOG_LEVEL)
    _SESSION = spark
    return spark


def stop_spark() -> None:
    """Stop the cached session (used by the pipeline CLI and tests)."""
    global _SESSION
    if _SESSION is not None:
        _SESSION.stop()
        _SESSION = None
    _cleanup_code_archive()

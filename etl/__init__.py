"""End-to-End ETL Data Engineering Pipeline (banking domain).

Package layout mirrors the pipeline stages described in the project proposal:

    extract  -> clean -> validate -> quarantine -> AI diagnose -> heal -> join -> load
"""

__all__ = ["config", "spark_session", "pipeline"]

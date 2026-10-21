"""Read-only profiling of the uploaded raw extracts.

The dashboard's **Datasets** page uses this module to show exactly what was
uploaded and what the pipeline is about to chew through: row counts, column
types, null rates, value ranges and a paginated preview straight from the CSV.

Deliberately pandas-only and Spark-free so it stays fast and can serve a request
without booting a SparkSession. Profiles are cached on disk-stat identity, so a
page refresh does not re-read a 100 MB file.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from etl import config

logger = logging.getLogger(__name__)

#: Rows sampled when computing column statistics. Stats are approximate above
#: this, which the API reports back so the UI can say so instead of pretending.
PROFILE_SAMPLE_ROWS = 200_000

#: Default page size for the raw preview table.
PREVIEW_LIMIT = 10
PREVIEW_MAX = 500

_CACHE: dict[str, tuple[tuple, dict]] = {}
_CACHE_LOCK = threading.Lock()


class DatasetNotFound(KeyError):
    """Raised when an unknown dataset name is requested."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _fingerprint(path: Path) -> tuple:
    """Identify a file precisely enough that a rewrite always invalidates the cache.

    Nanosecond mtime matters: an edit inside the same second as the previous read
    would otherwise look unchanged and serve a stale profile.
    """
    stat = path.stat()
    return (str(path), stat.st_size, stat.st_mtime_ns)


def _approx_rows(path: Path) -> int:
    """Count data rows by streaming the file and counting newlines.

    The extracts are machine-generated with no embedded newlines in quoted
    fields, so a newline count is exact and needs O(1) memory instead of pulling
    a million rows into pandas just to call ``len()``.
    """
    total = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            total += chunk.count(b"\n")
    return max(total - 1, 0)  # minus the header row


#: Column names we treat as opaque identifiers even though they look numeric.
IDENTIFIER_PATTERNS = ("_ID", "_Number", "_Account", "Timestamp", "Date_")


def _is_identifier(name: str) -> bool:
    return any(marker in name for marker in IDENTIFIER_PATTERNS)


def _numeric_view(series):
    """Coerce a string column to numbers when essentially every *present* value parses.

    The ratio is taken over non-null values only: an 0.09%-null ``Amount`` column
    is numeric, and so is a 3-row test fixture with one blank cell.
    """
    import pandas as pd

    present = series.dropna()
    if present.empty:
        return None
    parsed = pd.to_numeric(present, errors="coerce")
    valid = int(parsed.notna().sum())
    if valid and valid / len(present) >= 0.95:
        return pd.to_numeric(series, errors="coerce")
    return None


def _looks_temporal(series) -> bool:
    """Guard against parsing digit-only columns (e.g. phone numbers) as dates."""
    sample = series.dropna().head(50).astype(str)
    if sample.empty:
        return False
    return bool(sample.str.contains(r"[-/:]", regex=True).mean() >= 0.5)


def _datetime_view(series):
    import pandas as pd

    present = series.dropna()
    if present.empty or not _looks_temporal(present):
        return None
    try:
        parsed = pd.to_datetime(series, errors="coerce", format="mixed")
    except (ValueError, TypeError):  # pragma: no cover - older pandas
        return None
    valid = int(parsed.dropna().shape[0])
    if valid and valid / len(present) >= 0.95:
        return parsed
    return None


def _column_role(name: str, numeric, temporal) -> str:
    if numeric is not None:
        return "numeric"
    if temporal is not None:
        return "datetime"
    if _is_identifier(name):
        return "identifier"
    return "categorical"


def _profile_columns(frame) -> list[dict]:
    profile: list[dict] = []
    for column in frame.columns:
        name = str(column)
        series = frame[column]
        nulls = int(series.isna().sum())
        non_null = series.dropna()
        numeric = None if _is_identifier(name) else _numeric_view(series)
        temporal = None if numeric is not None else _datetime_view(non_null)

        entry: dict[str, Any] = {
            "name": name,
            "dtype": "numeric" if numeric is not None else str(series.dtype),
            "role": _column_role(name, numeric, temporal),
            "nulls": nulls,
            "null_pct": round(nulls / max(len(series), 1) * 100, 2),
            "distinct": int(series.nunique(dropna=True)),
        }

        if numeric is not None and not numeric.dropna().empty:
            values = numeric.dropna()
            entry["min"] = round(float(values.min()), 2)
            entry["max"] = round(float(values.max()), 2)
            entry["mean"] = round(float(values.mean()), 2)
            # Surfacing a negative minimum is how the Datasets page shows the
            # seeded sign corruption before the pipeline ever runs.
            entry["negative"] = int((values < 0).sum())
        elif temporal is not None and not temporal.dropna().empty:
            entry["min"] = str(temporal.min())
            entry["max"] = str(temporal.max())
        elif not non_null.empty:
            entry["min"] = str(non_null.min())
            entry["max"] = str(non_null.max())

        example = non_null.iloc[0] if not non_null.empty else None
        entry["example"] = None if example is None else str(example)
        profile.append(entry)
    return profile


def _read(path: Path, limit: int | None = None):
    """Read a CSV as strings so nothing is silently coerced before profiling."""
    import pandas as pd

    kwargs: dict[str, Any] = {"dtype": str, "keep_default_na": False, "na_values": [""]}
    if limit is not None:
        kwargs["nrows"] = limit
    return pd.read_csv(path, **kwargs)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def dataset_names() -> list[str]:
    return list(config.RAW_DATASETS)


def _entry(name: str) -> dict[str, Any]:
    try:
        return config.RAW_DATASETS[name]
    except KeyError as exc:
        raise DatasetNotFound(name) from exc


def _missing_payload(name: str, entry: dict[str, Any]) -> dict:
    return {
        "name": name,
        "label": entry["label"],
        "file": Path(entry["path"]).name,
        "description": entry["description"],
        "role": entry["role"],
        "key": entry["key"],
        "available": False,
        "path": _relative(Path(entry["path"])),
        "rows": 0,
        "columns": 0,
        "size_bytes": 0,
        "size_human": "0 B",
        "modified_at": None,
        "message": f"{Path(entry['path']).name} was not found on disk.",
        "column_profile": [],
        "preview": [],
    }


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(config.PROJECT_ROOT))
    except ValueError:
        return str(path)


def profile(name: str, *, preview_limit: int = PREVIEW_LIMIT) -> dict:
    """Full description of one uploaded dataset, including a data preview."""
    entry = _entry(name)
    path = Path(entry["path"])
    if not path.exists():
        return _missing_payload(name, entry)

    fingerprint = _fingerprint(path)
    with _CACHE_LOCK:
        cached = _CACHE.get(name)
    if cached and cached[0] == fingerprint:
        payload = cached[1]
        return {**payload, "preview": payload["_sample"][:preview_limit]}

    # Never pull more than PROFILE_SAMPLE_ROWS into memory: the fact table is
    # 1M rows and the stats are stable long before that.
    frame = _read(path, limit=PROFILE_SAMPLE_ROWS)
    rows = _approx_rows(path)
    profile_columns = _profile_columns(frame)
    sample = frame.head(PREVIEW_MAX).fillna("").astype(str).to_dict(orient="records")
    stat = path.stat()

    payload = {
        "name": name,
        "label": entry["label"],
        "file": path.name,
        "path": _relative(path),
        "description": entry["description"],
        "role": entry["role"],
        "key": entry["key"],
        "available": True,
        "rows": rows,
        "columns": len(frame.columns),
        "size_bytes": stat.st_size,
        "size_human": _human_size(stat.st_size),
        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        "profiled_rows": len(frame),
        "sampled": len(frame) < rows,
        "column_profile": profile_columns,
        "column_names": [str(column) for column in frame.columns],
        "preview": sample[:preview_limit],
        "_sample": sample,
    }

    with _CACHE_LOCK:
        _CACHE[name] = (fingerprint, payload)

    return payload


def summary(name: str) -> dict:
    """Cheap header-only description (no preview, no column stats)."""
    payload = profile(name)
    return {key: value for key, value in payload.items() if not key.startswith("_") and key != "preview"}


def list_datasets() -> dict:
    """Every uploaded dataset with metadata and a small preview."""
    items = [profile(name) for name in dataset_names()]
    total_rows = sum(int(item.get("rows") or 0) for item in items)
    total_bytes = sum(int(item.get("size_bytes") or 0) for item in items)
    return {
        "items": items,
        "count": len(items),
        "total_rows": total_rows,
        "total_bytes": total_bytes,
        "total_size_human": _human_size(total_bytes),
        "raw_dir": _relative(config.RAW_DIR),
    }


def preview(name: str, *, offset: int = 0, limit: int = PREVIEW_LIMIT) -> dict:
    """Paginate the head of the raw file for the preview table."""
    entry = _entry(name)
    path = Path(entry["path"])
    if not path.exists():
        return {"name": name, "items": [], "offset": offset, "limit": limit, "total": 0}

    limit = max(1, min(int(limit), PREVIEW_MAX))
    offset = max(0, int(offset))
    frame = _read(path, limit=offset + limit)
    total = _approx_rows(path)
    window = frame.iloc[offset : offset + limit].fillna("").astype(str)
    return {
        "name": name,
        "file": path.name,
        "items": window.to_dict(orient="records"),
        "columns": [str(column) for column in frame.columns],
        "offset": offset,
        "limit": limit,
        "total": total,
        "has_more": offset + limit < total,
    }


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def main() -> None:  # pragma: no cover - manual inspection helper
    """``python -m etl.datasets`` prints what the Datasets page would show."""
    payload = list_datasets()
    print(f"raw dir: {payload['raw_dir']}")
    for item in payload["items"]:
        print(
            f"\n{item['label']:<14} {item['file']:<18} "
            f"{item['rows']:>10,} rows  {item['size_human']:>9}  {item['columns']} columns"
        )
        for column in item["column_profile"]:
            print(
                f"    {column['name']:<22} {column['role']:<12} "
                f"nulls {column['nulls']:>7,} ({column['null_pct']}%)  "
                f"distinct {column['distinct']:>8,}"
            )


if __name__ == "__main__":  # pragma: no cover
    main()

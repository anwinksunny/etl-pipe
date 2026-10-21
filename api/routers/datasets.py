"""Uploaded-dataset inspection endpoints.

Backing the dashboard's **Datasets** page: what was uploaded, how big it is, what
each column holds, and a paginated preview read straight from the CSV.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from etl import datasets

router = APIRouter(prefix="/api/datasets", tags=["datasets"])


@router.get("")
def list_datasets() -> dict:
    """Every uploaded extract with metadata, a column profile and a small preview."""
    return datasets.list_datasets()


@router.get("/{name}")
def dataset_detail(
    name: str,
    limit: int = Query(default=datasets.PREVIEW_LIMIT, ge=1, le=datasets.PREVIEW_MAX),
) -> dict:
    """One dataset: full column profile plus the head of the file."""
    try:
        return datasets.profile(name, preview_limit=limit)
    except datasets.DatasetNotFound:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown dataset '{name}'. Available: {', '.join(datasets.dataset_names())}",
        ) from None


@router.get("/{name}/preview")
def dataset_preview(
    name: str,
    offset: int = Query(default=0, ge=0, le=100_000),
    limit: int = Query(default=datasets.PREVIEW_LIMIT, ge=1, le=datasets.PREVIEW_MAX),
) -> dict:
    """Page through the raw file (head-only, so pagination stays fast)."""
    try:
        return datasets.preview(name, offset=offset, limit=limit)
    except datasets.DatasetNotFound:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown dataset '{name}'. Available: {', '.join(datasets.dataset_names())}",
        ) from None

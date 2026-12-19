"""Projected / externally supplied forecast observation paths (Section 34.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from ..enums import ObservationOrigin
from .types import ObservationPath, PathCategory, PathPoint, _opt_utc

__all__ = (
    "create_projected_path",
)


def create_projected_path(
    path_id: str,
    *,
    observable_reference: str,
    points: Sequence[PathPoint],
    unit: str,
    currency: str | None = None,
    model_reference: str | None = None,
    issued_at: datetime | None = None,
    **kwargs: Any,
) -> ObservationPath:
    """Create an externally supplied forecast/projected path with all points marked ``is_realised=False``."""
    pts = tuple(replace(p, is_realised=False) for p in points)
    meta = dict(kwargs.pop("metadata", {}) or {})
    if model_reference is not None:
        meta["model_reference"] = model_reference
    if issued_at is not None:
        meta["issued_at"] = _opt_utc(issued_at, "issued_at").isoformat()  # type: ignore[union-attr]
    kwargs.pop("category", None)
    kwargs.pop("origin", None)
    return ObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        category=PathCategory.FORECAST,
        points=pts,
        unit=unit,
        currency=currency,
        is_complete=False,
        origin=ObservationOrigin.CALCULATED,
        metadata=meta,
        **kwargs,
    )

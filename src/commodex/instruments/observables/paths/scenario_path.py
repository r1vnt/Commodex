"""Hypothetical scenario and simulated observation paths (Section 34.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from ..enums import ObservationOrigin
from .types import ObservationPath, PathCategory, PathPoint

__all__ = (
    "create_scenario_path",
    "create_simulated_path",
)


def create_scenario_path(
    path_id: str,
    *,
    observable_reference: str,
    points: Sequence[PathPoint],
    unit: str,
    scenario_name: str,
    currency: str | None = None,
    **kwargs: Any,
) -> ObservationPath:
    """Create a hypothetical scenario path strictly marked ``is_realised=False``."""
    pts = tuple(replace(p, is_realised=False) for p in points)
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["scenario_name"] = scenario_name
    kwargs.pop("category", None)
    kwargs.pop("origin", None)
    return ObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        category=PathCategory.SCENARIO,
        points=pts,
        unit=unit,
        currency=currency,
        is_complete=False,
        origin=ObservationOrigin.CALCULATED,
        metadata=meta,
        **kwargs,
    )


def create_simulated_path(
    path_id: str,
    *,
    observable_reference: str,
    points: Sequence[PathPoint],
    unit: str,
    simulation_run_id: str,
    path_index: int = 0,
    currency: str | None = None,
    **kwargs: Any,
) -> ObservationPath:
    """Create a numerical-model simulated path strictly marked ``is_realised=False``."""
    pts = tuple(replace(p, is_realised=False) for p in points)
    meta = dict(kwargs.pop("metadata", {}) or {})
    meta["simulation_run_id"] = simulation_run_id
    meta["path_index"] = path_index
    kwargs.pop("category", None)
    kwargs.pop("origin", None)
    return ObservationPath(
        path_id=path_id,
        observable_reference=observable_reference,
        category=PathCategory.SIMULATED,
        points=pts,
        unit=unit,
        currency=currency,
        is_complete=False,
        origin=ObservationOrigin.CALCULATED,
        metadata=meta,
        **kwargs,
    )

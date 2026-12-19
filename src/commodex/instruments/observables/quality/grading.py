"""Commodity grading observations (metals, grains, coffee, cocoa, cotton, dairy, Section 18.1)."""

from __future__ import annotations

from typing import Any

from .enums import CommodityQualitySector
from .types import GradingObservation

__all__ = (
    "GradingObservation",
    "create_grading_observation",
)


def create_grading_observation(
    grading_id: str,
    *,
    observed_grade: str,
    commodity_sector: CommodityQualitySector | str,
    **kwargs: Any,
) -> GradingObservation:
    """Create an immutable :class:`GradingObservation`."""
    return GradingObservation(
        grading_id=grading_id,
        observed_grade=observed_grade,
        commodity_sector=commodity_sector,
        **kwargs,
    )

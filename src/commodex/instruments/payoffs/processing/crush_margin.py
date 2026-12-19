"""Oilseed crush margin payoff converting oilseeds (soybeans, canola) into oil and meal (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ProcessCategory
from .processing_margin import ProcessingMarginPayoff

__all__ = ("CrushMarginPayoff",)


@dataclass(frozen=True, kw_only=True)
class CrushMarginPayoff(ProcessingMarginPayoff):
    """Oilseed crushing input-output margin (oilseed -> vegetable oil + meal)."""

    process_category: ProcessCategory = ProcessCategory.OILSEED_CRUSHING
    run_unit: str = "t"

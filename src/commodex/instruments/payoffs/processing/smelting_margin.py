"""Smelting / refining margin payoff converting metal concentrates to refined metal (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ProcessCategory
from .processing_margin import ProcessingMarginPayoff

__all__ = ("SmeltingMarginPayoff",)


@dataclass(frozen=True, kw_only=True)
class SmeltingMarginPayoff(ProcessingMarginPayoff):
    """Smelter input-output margin (concentrate -> refined metal + coproducts/byproducts - energy/emissions)."""

    process_category: ProcessCategory = ProcessCategory.SMELTING
    run_unit: str = "t"

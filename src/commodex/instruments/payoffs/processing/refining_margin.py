"""Refining margin payoff converting crude oil feedstocks into refined petroleum products (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ProcessCategory
from .processing_margin import ProcessingMarginPayoff

__all__ = ("RefiningMarginPayoff",)


@dataclass(frozen=True, kw_only=True)
class RefiningMarginPayoff(ProcessingMarginPayoff):
    """Refinery input-output margin (crude oil -> gasoline, diesel, jet, fuel oil)."""

    process_category: ProcessCategory = ProcessCategory.REFINERY
    run_unit: str = "bbl"

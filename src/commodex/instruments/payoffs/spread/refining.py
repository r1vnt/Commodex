"""Multi-product crude refining margin ``sum(y_i * P_product) - sum(x_j * P_feedstock) - C`` (Section 13.3 & 13.4)."""

from __future__ import annotations

from dataclasses import dataclass

from .processing import ProcessingSpreadPayoff

__all__ = ("RefiningSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class RefiningSpreadPayoff(ProcessingSpreadPayoff):
    """Multi-product refinery margin over explicit product yield slate, feedstock slate, and refining cost."""

"""Commodity hedging fence strategy (costless collar preserving put and call legs) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass

from .collar import CollarPayoff

__all__ = ("FencePayoff",)


@dataclass(frozen=True, kw_only=True)
class FencePayoff(CollarPayoff):
    """Commodity hedging fence (zero-cost/costless collar preserving floor put and cap call legs)."""

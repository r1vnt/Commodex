"""Commodity seagull strategy (3-leg bullish/consumer or bearish/producer spread + short wing) (Section 29)."""

from __future__ import annotations

from dataclasses import dataclass

from .three_way_collar import ThreeWayCollarPayoff

__all__ = ("SeagullPayoff",)


@dataclass(frozen=True, kw_only=True)
class SeagullPayoff(ThreeWayCollarPayoff):
    """Three-leg seagull option structure (bearish/producer or bullish/consumer) preserving all 3 option legs."""

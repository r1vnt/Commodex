"""Deliver-or-pay (DoP) physical supply payoff penalising seller delivery deficiencies (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .base import PhysicalSide
from .shortfall import ShortfallPayoff

__all__ = ("DeliverOrPayPayoff",)


@dataclass(frozen=True, kw_only=True)
class DeliverOrPayPayoff(ShortfallPayoff):
    """Seller obligation to deliver committed volume or pay deficiency compensation (``Deliver-or-Pay``)."""

    side: PhysicalSide = PhysicalSide.SELLER

"""References used by swaps, all from the shared layers.

Swaps never import Spot, Forwards or Futures. A swap that refers to one of
those instruments (a linked physical exchange, a futures contract a floating
price follows) names it through a shared :class:`InstrumentReference` or, once
it moves to the shared observables layer, a pinned futures reference.
"""

from __future__ import annotations

from ...core.conventions.types import ConventionReference
from ..base.contract import MasterAgreementReference
from ..base.references import BenchmarkReference, LocationReference, MarketReference
from ..base.types import CalendarReference, InstrumentReference, PartyReference
from ..observables.types import CommodityReference
from ..specifications.types import SpecificationReference

__all__ = [
    "BenchmarkReference",
    "CalendarReference",
    "CommodityReference",
    "ConventionReference",
    "InstrumentReference",
    "LocationReference",
    "MarketReference",
    "MasterAgreementReference",
    "PartyReference",
    "SpecificationReference",
]

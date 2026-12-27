"""References used by futures, all from the shared layers (never from Spot or Forwards).

:class:`PinnedFuturesReference` is the one futures-specific reference: a
contract that settles or prices against another future names that exact
listed contract. It cannot say "the front month": a pinned reference is fixed
when the referring contract is created and never follows the chain.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...core.conventions.types import ConventionReference
from ..base.references import (
    BenchmarkReference,
    GradeReference,
    LocationReference,
    MarketReference,
)
from ..base.types import CalendarReference, InstrumentReference, PartyReference
from ..lifecycle.types import LifecycleReference
from ..observables.fixings.pinned import (
    PinnedFuturesReference as SharedPinnedFuturesReference,
)
from ..observables.types import CommodityReference
from ..specifications.trading.position_limits import PositionLimitReference
from ..specifications.types import SpecificationReference
from .enums import PinnedPrice
from .exceptions import FuturesValidationError

__all__ = [
    "BenchmarkReference",
    "CalendarReference",
    "CommodityReference",
    "ConventionReference",
    "GradeReference",
    "InstrumentReference",
    "LifecycleReference",
    "LocationReference",
    "MarketReference",
    "PartyReference",
    "PinnedFuturesReference",
    "PositionLimitReference",
    "SpecificationReference",
]

@dataclass(frozen=True, slots=True, kw_only=True)
class PinnedFuturesReference(SharedPinnedFuturesReference):
    """One exact listed contract that another contract settles or prices against.

    The shared reference from ``observables/fixings/pinned.py``, raising
    :class:`FuturesValidationError` so Futures callers see their own errors.
    See the shared class for the rules (no chain positions, a dated maturity).
    """

    @classmethod
    def _error(cls) -> type[Exception]:
        return FuturesValidationError

    @classmethod
    def to(cls, instrument, *, price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT) -> PinnedFuturesReference:
        """A pinned reference to the listed ``instrument`` (a FuturesInstrument)."""
        return super(PinnedFuturesReference, cls).to.__func__(cls, instrument, price=price)

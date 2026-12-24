"""The evaluated state of a listed future at a stated cutoff.

A :class:`ResolvedFuture` is what is known about one contract (and optionally
one holding in it) at ``as_of``: its listing status, the latest settlement
price visible at that time, and what is still outstanding. It is produced by
resolution; it never changes the instrument it describes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..enums import HoldingStatus, ListingStatus
from ..exceptions import FuturesValidationError

__all__ = ["ResolvedFuture"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedFuture:
    """One contract's state at ``as_of``; nothing here is inferred beyond the supplied records."""

    instrument: object  # FuturesInstrument (typed loosely to keep results free of an import cycle)
    as_of: datetime
    listing_status: ListingStatus
    holding: object | None = None  # FuturesHolding at as_of, when an account is being resolved
    settlement_price: Decimal | None = None
    settlement_date: date | None = None
    outstanding: tuple[str, ...] = ()  # requirement ids still unmet at as_of
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.as_of, datetime) or self.as_of.utcoffset() is None:
            raise FuturesValidationError("as_of must be a timezone-aware datetime")
        object.__setattr__(self, "listing_status", ListingStatus(self.listing_status))
        if (self.settlement_price is None) != (self.settlement_date is None):
            raise FuturesValidationError("A settlement price comes with its settlement date")
        if self.holding is not None and self.holding.instrument.instrument_id != self.instrument.instrument_id:
            raise FuturesValidationError("The holding is in a different contract")
        object.__setattr__(self, "outstanding", tuple(self.outstanding))
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))

    @property
    def is_resolved(self) -> bool:
        return not self.outstanding

    @property
    def holding_status(self) -> HoldingStatus | None:
        return getattr(self.holding, "status", None)

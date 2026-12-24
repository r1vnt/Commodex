"""References used by futures, all from the shared layers (never from Spot or Forwards).

:class:`PinnedFuturesReference` is the one futures-specific reference: a
contract that settles or prices against another future names that exact
listed contract. It cannot say "the front month": a pinned reference is fixed
when the referring contract is created and never follows the chain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ...core.calendar.types import YearMonth
from ...core.conventions.types import ConventionReference
from ..base.references import (
    BenchmarkReference,
    GradeReference,
    LocationReference,
    MarketReference,
)
from ..base.types import CalendarReference, InstrumentReference, PartyReference
from ..lifecycle.types import LifecycleReference
from ..observables.types import CommodityReference
from ..specifications.trading.position_limits import PositionLimitReference
from ..specifications.types import SpecificationReference
from .enums import PinnedPrice
from .exceptions import FuturesValidationError
from .identifiers import InstrumentId, ProductId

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

#: Words and tokens that describe a position in the chain rather than a listed contract.
_RELATIVE = re.compile(
    r"front|nearby|generic|continuous|rolling|active|prompt[-_ ]?month|next[-_ ]?month"
    r"|(^|[^a-z0-9])[cm]\d{1,2}$|\b\d+(st|nd|rd|th)\b"
    r"|^[a-z]{1,4}\d{1,2}(\s+[a-z]+)?$",  # generic tickers: a root and a chain rank, e.g. CL1 or CO2 Comdty
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PinnedFuturesReference:
    """One exact listed contract that another contract settles or prices against.

    ``maturity`` is the referenced contract's maturity name (``2027-03``,
    ``2027-03-17``, ``Q1-2027``) and must name a dated maturity; ids and
    maturities that describe a chain position (``front``, ``nearby``,
    ``CL1``, ``M1``, ``2nd``) are refused, because the reference must not move
    when the chain rolls. ``price`` says whether the final or the daily
    settlement price of that contract is used.
    """

    instrument_id: InstrumentId
    product_id: ProductId
    maturity: str
    contract_month: YearMonth | None = None
    price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "price", PinnedPrice(self.price))
        if not isinstance(self.maturity, str) or not self.maturity.strip():
            raise FuturesValidationError("A pinned reference names the referenced maturity")
        object.__setattr__(self, "maturity", self.maturity.strip())
        if self.contract_month is not None and not isinstance(self.contract_month, YearMonth):
            raise FuturesValidationError("contract_month must be a YearMonth")
        for name in ("instrument_id", "maturity"):
            if _RELATIVE.search(str(getattr(self, name))):
                raise FuturesValidationError(
                    f"{name} {getattr(self, name)!r} describes a chain position; pin the exact listed contract")
        if not re.search(r"\d{4}", self.maturity):
            raise FuturesValidationError(f"Maturity {self.maturity!r} does not name a dated contract")

    @classmethod
    def to(cls, instrument, *, price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT) -> PinnedFuturesReference:
        """A pinned reference to the listed ``instrument`` (a FuturesInstrument)."""
        try:
            return cls(instrument_id=instrument.instrument_id, product_id=instrument.product_id,
                       maturity=instrument.maturity.name, contract_month=instrument.maturity.contract_month,
                       price=price)
        except AttributeError as error:
            raise FuturesValidationError("Pin a listed FuturesInstrument") from error

    def matches(self, instrument) -> bool:
        """True if ``instrument`` is the pinned contract."""
        return (getattr(instrument, "instrument_id", None) == self.instrument_id
                and getattr(instrument, "product_id", None) == self.product_id)

    def as_instrument_reference(self, role: str = "settlement_reference") -> InstrumentReference:
        return InstrumentReference(instrument_id=self.instrument_id, role=role)

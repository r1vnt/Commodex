"""Core immutable data models for market quote records (Section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..types import ObservableId, ObservableReference, ObservationReference, ObservationWindow
from .quote_size import QuoteSize
from .quote_status import QuoteCondition
from .timestamps import QuoteTimestamps

__all__ = (
    "MarketQuoteRecord",
    "LastTradeQuote",
    "OHLCQuote",
    "VolumeObservation",
    "OpenInterestObservation",
    "BidAskSpread",
    "LiquiditySnapshot",
)


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < 0:
        raise ValueError(f"{name} cannot be negative")
    return dec


def _coerce_ref(ref: ObservableReference | ObservationReference | ObservableId | str) -> ObservableReference:
    if isinstance(ref, ObservableReference):
        return ref
    if isinstance(ref, ObservationReference):
        return ObservableReference(
            observable_id=ref.observation_id,
            observation_type=ref.observation_type,
            provider_id=ref.provider_id,
            benchmark_id=ref.benchmark_id,
            unit=ref.unit,
            currency=ref.currency,
            calendar_id=ref.calendar_id,
            version=ref.version,
        )
    return ObservableReference(observable_id=ObservableId(str(ref)))


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketQuoteRecord:
    """Lightweight top-of-book market quotation record (never silently repairs crossed/incomplete pairs)."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    currency: str
    quotation_unit: str
    bid: Decimal | None = None
    ask: Decimal | None = None
    bid_size: QuoteSize | None = None
    ask_size: QuoteSize | None = None
    last_trade_price: Decimal | None = None
    last_trade_size: QuoteSize | None = None
    timestamps: QuoteTimestamps = field(default_factory=QuoteTimestamps)
    condition: QuoteCondition | str = QuoteCondition.UNKNOWN
    venue_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_ref(self.observable_reference))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        if self.bid is not None:
            object.__setattr__(self, "bid", _exact_decimal(self.bid, "bid"))
        if self.ask is not None:
            object.__setattr__(self, "ask", _exact_decimal(self.ask, "ask"))
        if self.bid_size is not None and not isinstance(self.bid_size, QuoteSize):
            raise TypeError("bid_size must be a QuoteSize or None")
        if self.ask_size is not None and not isinstance(self.ask_size, QuoteSize):
            raise TypeError("ask_size must be a QuoteSize or None")
        if self.last_trade_price is not None:
            object.__setattr__(self, "last_trade_price", _exact_decimal(self.last_trade_price, "last_trade_price"))
        if self.last_trade_size is not None and not isinstance(self.last_trade_size, QuoteSize):
            raise TypeError("last_trade_size must be a QuoteSize or None")
        if not isinstance(self.timestamps, QuoteTimestamps):
            raise TypeError("timestamps must be a QuoteTimestamps instance")
        object.__setattr__(self, "condition", QuoteCondition(str(self.condition).strip().lower()))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", _text(self.venue_id, "venue_id"))
        object.__setattr__(self, "metadata", MappingProxyType(dict(sorted(self.metadata.items()))))

    @property
    def is_complete_pair(self) -> bool:
        return self.bid is not None and self.ask is not None

    @property
    def is_crossed(self) -> bool:
        return self.bid is not None and self.ask is not None and self.bid > self.ask

    @property
    def is_locked(self) -> bool:
        return self.bid is not None and self.ask is not None and self.bid == self.ask


@dataclass(frozen=True, slots=True, kw_only=True)
class BidAskSpread:
    """Deterministic bid-ask spread and midpoint calculation result."""

    bid: Decimal
    ask: Decimal
    spread: Decimal
    midpoint: Decimal
    relative_spread: Decimal | None
    currency: str
    quotation_unit: str
    is_crossed: bool = False
    is_locked: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class LastTradeQuote:
    """Most recent executed transaction quote."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    price: Decimal
    currency: str
    quotation_unit: str
    size: QuoteSize | None = None
    timestamps: QuoteTimestamps = field(default_factory=QuoteTimestamps)
    condition: QuoteCondition | str = QuoteCondition.EXECUTABLE
    trade_id: str | None = None
    venue_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_ref(self.observable_reference))
        object.__setattr__(self, "price", _exact_decimal(self.price, "price"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        if self.size is not None and not isinstance(self.size, QuoteSize):
            raise TypeError("size must be a QuoteSize or None")
        if not isinstance(self.timestamps, QuoteTimestamps):
            raise TypeError("timestamps must be a QuoteTimestamps instance")
        object.__setattr__(self, "condition", QuoteCondition(str(self.condition).strip().lower()))
        if self.trade_id is not None:
            object.__setattr__(self, "trade_id", _text(self.trade_id, "trade_id"))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", _text(self.venue_id, "venue_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class OHLCQuote:
    """Open, high, low, close market summary over an interval or trading date (never silently clamps bounds)."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    currency: str
    quotation_unit: str
    volume: Decimal | None = None
    open_interest: Decimal | None = None
    observation_date: date | None = None
    observation_window: ObservationWindow | None = None
    timestamps: QuoteTimestamps = field(default_factory=QuoteTimestamps)
    condition: QuoteCondition | str = QuoteCondition.CLOSING

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_ref(self.observable_reference))
        object.__setattr__(self, "open", _exact_decimal(self.open, "open"))
        object.__setattr__(self, "high", _exact_decimal(self.high, "high"))
        object.__setattr__(self, "low", _exact_decimal(self.low, "low"))
        object.__setattr__(self, "close", _exact_decimal(self.close, "close"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        if self.volume is not None:
            object.__setattr__(self, "volume", _non_negative_decimal(self.volume, "volume"))
        if self.open_interest is not None:
            object.__setattr__(self, "open_interest", _non_negative_decimal(self.open_interest, "open_interest"))
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("observation_date must be an exact civil date or None")
        if self.observation_window is not None and not isinstance(self.observation_window, ObservationWindow):
            raise TypeError("observation_window must be an ObservationWindow or None")
        if not isinstance(self.timestamps, QuoteTimestamps):
            raise TypeError("timestamps must be a QuoteTimestamps instance")
        object.__setattr__(self, "condition", QuoteCondition(str(self.condition).strip().lower()))


@dataclass(frozen=True, slots=True, kw_only=True)
class VolumeObservation:
    """Executed market volume over a trading date or observation window."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    quantity: Decimal
    unit: str = "lot"
    observation_date: date | None = None
    observation_window: ObservationWindow | None = None
    trade_count: int | None = None
    timestamps: QuoteTimestamps = field(default_factory=QuoteTimestamps)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_ref(self.observable_reference))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.observation_date is not None and type(self.observation_date) is not date:
            raise TypeError("observation_date must be an exact civil date or None")
        if self.observation_window is not None and not isinstance(self.observation_window, ObservationWindow):
            raise TypeError("observation_window must be an ObservationWindow or None")
        if self.trade_count is not None:
            if isinstance(self.trade_count, bool) or not isinstance(self.trade_count, int) or self.trade_count < 0:
                raise ValueError("trade_count must be a non-negative integer or None")
        if not isinstance(self.timestamps, QuoteTimestamps):
            raise TypeError("timestamps must be a QuoteTimestamps instance")


@dataclass(frozen=True, slots=True, kw_only=True)
class OpenInterestObservation:
    """Outstanding contract count / open interest as of a trading date."""

    observable_reference: ObservableReference | ObservationReference | ObservableId | str
    contracts: Decimal
    observation_date: date
    change: Decimal | None = None
    unit: str = "lot"
    timestamps: QuoteTimestamps = field(default_factory=QuoteTimestamps)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_reference", _coerce_ref(self.observable_reference))
        object.__setattr__(self, "contracts", _non_negative_decimal(self.contracts, "contracts"))
        if type(self.observation_date) is not date:
            raise TypeError("observation_date must be an exact civil date")
        if self.change is not None:
            object.__setattr__(self, "change", _exact_decimal(self.change, "change"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.timestamps, QuoteTimestamps):
            raise TypeError("timestamps must be a QuoteTimestamps instance")


@dataclass(frozen=True, slots=True, kw_only=True)
class LiquiditySnapshot:
    """Lightweight top-of-book liquidity summary (not a full order-book reconstruction)."""

    observable_reference: ObservableReference
    bid_size: QuoteSize | None = None
    ask_size: QuoteSize | None = None
    top_of_book_size: Decimal | None = None
    size_imbalance: Decimal | None = None
    spread: BidAskSpread | None = None
    volume: VolumeObservation | None = None
    open_interest: OpenInterestObservation | None = None
    is_two_sided: bool = False

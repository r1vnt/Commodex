"""Core immutable types and enums for instrument listings (Section 6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp, YearMonth
from ...specifications.identifiers import (
    InstrumentId,
    ProductId,
    SpecificationVersion,
    VenueId,
    _Identifier,
    _text,
)
from ..types import (
    LifecycleMetadata,
    TemporalPoint,
    _opt_text,
    _temporal_point,
    _utc_instant,
)

__all__ = (
    "ListingId",
    "ListingStatus",
    "ListingKind",
    "ListingHorizonKind",
    "ListingRecord",
)


class ListingId(_Identifier):
    """Unique identifier for a contract listing record."""

    __slots__ = ()


class ListingStatus(StrEnum):
    """Lifecycle status of an instrument listing, separating projected from confirmed listings."""

    PROJECTED = "projected"
    ANNOUNCED = "announced"
    LISTED_CONFIRMED = "listed_confirmed"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    RELISTED = "relisted"
    DELISTED = "delisted"
    DISCONTINUED = "discontinued"
    REPLACED = "replaced"
    WITHDRAWN = "withdrawn"

    @property
    def is_confirmed_status(self) -> bool:
        return self in _CONFIRMED_LISTING_STATUSES

    @property
    def is_trade_eligible_status(self) -> bool:
        return self in {ListingStatus.ACTIVE, ListingStatus.RELISTED}


_CONFIRMED_LISTING_STATUSES: frozenset[ListingStatus] = frozenset(
    {
        ListingStatus.LISTED_CONFIRMED,
        ListingStatus.ACTIVE,
        ListingStatus.SUSPENDED,
        ListingStatus.RELISTED,
        ListingStatus.DELISTED,
        ListingStatus.REPLACED,
    }
)


class ListingKind(StrEnum):
    """Classification of a listed contract series."""

    STANDARD = "standard"
    SERIAL = "serial"
    DEFERRED = "deferred"
    IRREGULAR = "irregular"
    OPTION_STRIKE = "option_strike"
    EXTERNAL = "external"


class ListingHorizonKind(StrEnum):
    """Dynamic listing horizon mechanisms supported by listing_cycles (Section 6.3)."""

    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    CALENDAR_YEAR = "calendar_year"
    SEASONAL = "seasonal"
    ROLLING_DAILY = "rolling_daily"
    ROLLING_WEEKLY = "rolling_weekly"
    IRREGULAR_PROMPT = "irregular_prompt"
    UNDERLYING_LINKED = "underlying_linked"
    OPTION_STRIKES = "option_strikes"
    EXTERNAL_LIST = "external_list"


@dataclass(frozen=True, slots=True, kw_only=True)
class ListingRecord:
    """Immutable state record for one projected or confirmed instrument listing.

    Strictly preserves the distinction between a rule-projected eligible contract
    (``status=PROJECTED``, ``is_confirmed=False``) and an exchange-confirmed
    listing (``is_confirmed=True``).
    """

    listing_id: ListingId
    instrument_id: InstrumentId
    product_id: ProductId
    venue_id: VenueId | None = None
    listing_kind: ListingKind = ListingKind.STANDARD
    status: ListingStatus = ListingStatus.PROJECTED
    is_confirmed: bool = False
    projected_listing_date: date | None = None
    confirmed_listing_date: date | None = None
    first_trade_date: date | None = None
    activated_at: TemporalPoint | None = None
    delisting_date: date | None = None
    contract_month: YearMonth | None = None
    prompt_date: date | None = None
    season_label: str | None = None
    underlying_instrument_id: InstrumentId | None = None
    strike: Decimal | None = None
    specification_version: SpecificationVersion | None = None
    replacement_product_id: ProductId | None = None
    source_id: str | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    metadata: LifecycleMetadata | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "listing_id", ListingId(self.listing_id))
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", VenueId(self.venue_id))
        object.__setattr__(self, "listing_kind", ListingKind(self.listing_kind))
        st = ListingStatus(self.status)
        object.__setattr__(self, "status", st)
        if type(self.is_confirmed) is not bool:
            raise TypeError("is_confirmed must be a bool")

        # Enforce strict separation between projected and confirmed listings
        if st is ListingStatus.PROJECTED and self.is_confirmed:
            raise ValueError("A PROJECTED listing cannot have is_confirmed=True")
        if st in {ListingStatus.LISTED_CONFIRMED, ListingStatus.ACTIVE, ListingStatus.RELISTED} and not self.is_confirmed:
            raise ValueError(f"Listing with status {st.value!r} must have is_confirmed=True")

        for attr in ("projected_listing_date", "confirmed_listing_date", "first_trade_date", "delisting_date", "prompt_date"):
            val = getattr(self, attr)
            if val is not None and type(val) is not date:
                raise TypeError(f"{attr} must be an exact civil date")
        object.__setattr__(self, "activated_at", _temporal_point(self.activated_at, "activated_at"))
        if self.contract_month is not None and not isinstance(self.contract_month, YearMonth):
            raise TypeError("contract_month must be a YearMonth")
        object.__setattr__(self, "season_label", _opt_text(self.season_label, "season_label"))
        if self.underlying_instrument_id is not None:
            object.__setattr__(self, "underlying_instrument_id", InstrumentId(self.underlying_instrument_id))
        if self.strike is not None:
            if isinstance(self.strike, bool) or not isinstance(self.strike, (Decimal, int)):
                raise TypeError("strike must be a Decimal or int")
            dec = Decimal(self.strike) if isinstance(self.strike, int) else self.strike
            if not dec.is_finite():
                raise ValueError("strike must be finite")
            object.__setattr__(self, "strike", dec)
        if self.specification_version is not None:
            object.__setattr__(self, "specification_version", SpecificationVersion(self.specification_version))
        if self.replacement_product_id is not None:
            object.__setattr__(self, "replacement_product_id", ProductId(self.replacement_product_id))
        object.__setattr__(self, "source_id", _opt_text(self.source_id, "source_id"))
        object.__setattr__(self, "published_at", _utc_instant(self.published_at, "published_at"))
        object.__setattr__(self, "recorded_at", _utc_instant(self.recorded_at, "recorded_at"))
        if self.metadata is not None and not isinstance(self.metadata, LifecycleMetadata):
            raise TypeError("metadata must be a LifecycleMetadata or None")

    @property
    def effective_listing_date(self) -> date | None:
        return self.confirmed_listing_date if self.confirmed_listing_date is not None else self.projected_listing_date

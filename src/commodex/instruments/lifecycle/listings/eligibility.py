"""Listing and trading availability eligibility checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .types import ListingRecord, ListingStatus

__all__ = (
    "ListingEligibilityResult",
    "check_listing_eligibility",
)


@dataclass(frozen=True, slots=True)
class ListingEligibilityResult:
    """Structured eligibility verdict for a single :class:`ListingRecord`."""

    listing_id: str
    instrument_id: str
    eligible: bool
    reasons: tuple[str, ...] = ()


def check_listing_eligibility(
    record: ListingRecord,
    *,
    as_of_date: date,
    underlying_available: bool = True,
    product_discontinued: bool = False,
    allow_runoff_if_discontinued: bool = True,
) -> ListingEligibilityResult:
    """Check whether ``record`` is confirmed, active, and eligible for trading on ``as_of_date``."""
    if not isinstance(record, ListingRecord):
        raise TypeError("record must be a ListingRecord")
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be an exact civil date")

    reasons: list[str] = []
    if not record.is_confirmed or record.status is ListingStatus.PROJECTED:
        reasons.append("Listing is projected only and has not been confirmed by the exchange/venue")
    if record.status is ListingStatus.SUSPENDED:
        reasons.append("Listing is currently suspended")
    elif record.status in {ListingStatus.DELISTED, ListingStatus.WITHDRAWN, ListingStatus.REPLACED}:
        reasons.append(f"Listing is in non-tradeable status {record.status.value!r}")
    elif record.is_confirmed and not record.status.is_trade_eligible_status:
        reasons.append(f"Listing status {record.status.value!r} is not yet activated for trading")

    if record.first_trade_date is not None and as_of_date < record.first_trade_date:
        reasons.append(f"Date {as_of_date} precedes first_trade_date {record.first_trade_date}")
    if record.delisting_date is not None and as_of_date >= record.delisting_date:
        reasons.append(f"Date {as_of_date} is on or after delisting_date {record.delisting_date}")
    if not underlying_available:
        reasons.append("Required underlying instrument is unavailable")
    if product_discontinued and not allow_runoff_if_discontinued:
        reasons.append("Parent product has been discontinued without runoff trading")

    return ListingEligibilityResult(
        listing_id=str(record.listing_id),
        instrument_id=str(record.instrument_id),
        eligible=not reasons,
        reasons=tuple(reasons),
    )

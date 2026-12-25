"""Step 1: the contract itself.

Specification version, contract dates, economics and listing status. This
step needs no holding: an instrument nobody holds still has dates, a listing
status and required prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ....core.calendar.lifecycle.types import ContractEvent
from ..base import FuturesInstrument
from ..enums import ListingStatus
from ..expiry.dates import ContractDates, contract_dates
from ..results.diagnostics import ComponentStatus, Severity

__all__ = ["ContractStep", "listing_status_at", "resolve_contract", "visible_events"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractStep:
    specification: str
    listing_status: ListingStatus
    dates: ContractDates
    events: tuple[ContractEvent, ...]
    status: ComponentStatus


def listing_status_at(instrument: FuturesInstrument, day: date, chain_entry=None) -> tuple[ListingStatus, str]:
    """The listing status on ``day``: from the chain entry when given, else from the trading dates."""
    if chain_entry is not None:
        return chain_entry.status_on(day), "listing record"
    from ..classification import listing_status

    lifecycle_status = listing_status(instrument.lifecycle, day)
    if lifecycle_status is ListingStatus.DELISTED:
        return lifecycle_status, "delisting in the lifecycle"
    first, last = instrument.first_trading_date, instrument.last_trading_date
    if lifecycle_status is ListingStatus.SUSPENDED and not (last is not None and day > last):
        return lifecycle_status, "suspension in the lifecycle"
    if last is not None and day > last:
        return ListingStatus.EXPIRED, "after the last trading day"
    if first is not None and day < first:
        return ListingStatus.LISTED, "before the first trading day"
    if first is None and last is None:
        return ListingStatus.LISTED, "no trading dates in the lifecycle"
    return ListingStatus.TRADING, "within the trading dates"


def _event_day(event: ContractEvent) -> date | None:
    value = event.value
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return value.value.date()  # UTCTimestamp


def visible_events(instrument: FuturesInstrument, day: date) -> tuple[ContractEvent, ...]:
    """Lifecycle events dated on or before ``day``, in date order."""
    events = [e for e in instrument.lifecycle.events if (d := _event_day(e)) is not None and d <= day]
    return tuple(sorted(events, key=lambda e: (_event_day(e), e.event_type.value, e.occurrence_index)))


def resolve_contract(state) -> ContractStep:
    instrument, day = state.instrument, state.as_of.date()
    status, basis = listing_status_at(instrument, day, state.inputs.chain_entry)
    dates = contract_dates(instrument, strict=False)
    component = ComponentStatus.RESOLVED
    for issue in dates.issues():
        component = ComponentStatus.PARTIAL
        state.diagnose("contract", "date_order", f"{issue.later.value} falls before {issue.earlier.value}",
                       Severity.WARNING)
    if basis == "no trading dates in the lifecycle":
        component = ComponentStatus.PARTIAL
        state.diagnose("contract", "no_trading_dates", "listing status assumed LISTED: the lifecycle has no "
                       "first or last trading day", Severity.WARNING)
    provider = state.context.product_provider
    if provider is not None and provider.product(str(instrument.product_id), on=day) is None:
        component = ComponentStatus.PARTIAL
        state.diagnose("contract", "product_unknown", f"the product provider has no definition of "
                       f"{instrument.product_id} in force on {day.isoformat()}", Severity.WARNING)
    return ContractStep(specification=str(instrument.specification.specification_id), listing_status=status,
                        dates=dates, events=visible_events(instrument, day), status=component)

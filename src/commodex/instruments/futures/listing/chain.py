"""Futures chains: the core listing chain, as listed futures contracts.

This module does not build chains. It reads them from the core:
``get_contract_chain_as_of`` (a contract cycle or a point-in-time listing
ledger) or a ``ListedContractSeries``, and turns each listed maturity into a
:class:`FuturesInstrument` through the product's series. On top of that it
selects (front, nth, nearest, most liquid) and filters (trading status,
delivery risk, maturity type), keeping projected contracts apart from
confirmed listings throughout.

A chain queried as of a past time contains only what was listed by then: the
core reconstructs the listing history, so later listings never leak in.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.cycles import enums as cycle_enums
from ....core.calendar.cycles.base import ContractListing
from ....core.calendar.cycles.generation import get_contract_chain_as_of
from ....core.calendar.cycles.historical import (
    ListingLedger,
    get_listed_contracts_as_of,
)
from ....core.calendar.types import YearMonth
from ...lifecycle.listings import types as listing_types
from ...lifecycle.listings.contract_series import ListedContractSeries
from ..base import FuturesInstrument
from ..enums import ListingStatus, MaturityType
from ..exceptions import FuturesValidationError
from .maturities import in_delivery_risk, maturity_for_tenor
from .series import ProductSeries

__all__ = ["ChainEntry", "FuturesChain", "chain_from_listings", "chain_from_source"]

_CYCLE_STATUS = {
    cycle_enums.ListingStatus.PROJECTED: ListingStatus.PROJECTED,
    cycle_enums.ListingStatus.VALID: ListingStatus.LISTED,
    cycle_enums.ListingStatus.ELIGIBLE: ListingStatus.LISTED,
    cycle_enums.ListingStatus.LISTED: ListingStatus.LISTED,
    cycle_enums.ListingStatus.ACTIVE: ListingStatus.TRADING,
    cycle_enums.ListingStatus.TRADABLE: ListingStatus.TRADING,
    cycle_enums.ListingStatus.SUSPENDED: ListingStatus.SUSPENDED,
    cycle_enums.ListingStatus.EXPIRED: ListingStatus.EXPIRED,
    cycle_enums.ListingStatus.DELISTED: ListingStatus.DELISTED,
    cycle_enums.ListingStatus.WITHDRAWN: ListingStatus.DELISTED,
}
_RECORD_STATUS = {
    listing_types.ListingStatus.PROJECTED: ListingStatus.PROJECTED,
    listing_types.ListingStatus.ANNOUNCED: ListingStatus.PROJECTED,
    listing_types.ListingStatus.LISTED_CONFIRMED: ListingStatus.LISTED,
    listing_types.ListingStatus.ACTIVE: ListingStatus.TRADING,
    listing_types.ListingStatus.RELISTED: ListingStatus.TRADING,
    listing_types.ListingStatus.SUSPENDED: ListingStatus.SUSPENDED,
    listing_types.ListingStatus.DELISTED: ListingStatus.DELISTED,
    listing_types.ListingStatus.DISCONTINUED: ListingStatus.DELISTED,
    listing_types.ListingStatus.REPLACED: ListingStatus.DELISTED,
    listing_types.ListingStatus.WITHDRAWN: ListingStatus.DELISTED,
}
_SELECTABLE = frozenset({ListingStatus.LISTED, ListingStatus.TRADING})


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainEntry:
    """One contract in a chain, with its listing status and whether it is only projected."""

    instrument: FuturesInstrument
    status: ListingStatus
    projected: bool
    listing: object | None = None  # the core ContractListing or ListingRecord it came from

    def status_on(self, day: date) -> ListingStatus:
        """The status on ``day``: a contract past its last trading day has expired whatever the listing says."""
        last = self.instrument.last_trading_date
        if last is not None and day > last and self.status not in (ListingStatus.DELISTED,):
            return ListingStatus.EXPIRED
        return self.status


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesChain:
    """Listed contracts of one product in maturity order, as known at ``as_of``."""

    product_id: str
    reference_date: date
    as_of: datetime | None
    entries: tuple[ChainEntry, ...]

    def __post_init__(self):
        entries = tuple(sorted(self.entries, key=lambda e: (e.instrument.maturity.start, e.instrument.maturity.end)))
        if not all(isinstance(e, ChainEntry) for e in entries):
            raise FuturesValidationError("A chain holds ChainEntry records")
        ids = [e.instrument.instrument_id for e in entries]
        if len(set(ids)) != len(ids):
            raise FuturesValidationError("A contract appears once in a chain")
        object.__setattr__(self, "entries", entries)

    # -- views -------------------------------------------------------------------------------

    @property
    def instruments(self) -> tuple[FuturesInstrument, ...]:
        return tuple(e.instrument for e in self.entries)

    @property
    def confirmed(self) -> FuturesChain:
        """Only contracts the exchange has listed."""
        return self._keep(lambda e: not e.projected)

    @property
    def projected(self) -> FuturesChain:
        """Only contracts expected under the listing rules but not yet listed."""
        return self._keep(lambda e: e.projected)

    def _keep(self, keep) -> FuturesChain:
        return FuturesChain(product_id=self.product_id, reference_date=self.reference_date, as_of=self.as_of,
                            entries=tuple(e for e in self.entries if keep(e)))

    def filter(self, *, statuses: Iterable[ListingStatus] | None = None,
               maturity_types: Iterable[MaturityType] | None = None, exclude_delivery_risk: bool = False,
               on: date | None = None) -> FuturesChain:
        """Contracts with a status in ``statuses`` and a type in ``maturity_types`` on ``on``.

        ``exclude_delivery_risk`` drops physically deliverable contracts a
        long holding could be delivered on (from first notice day).
        """
        day = on or self.reference_date
        wanted = None if statuses is None else {ListingStatus(s) for s in statuses}
        kinds = None if maturity_types is None else {MaturityType(k) for k in maturity_types}
        return self._keep(lambda e: (wanted is None or e.status_on(day) in wanted)
                          and (kinds is None or e.instrument.maturity.maturity_type in kinds)
                          and not (exclude_delivery_risk and in_delivery_risk(e.instrument, day)))

    # -- selection ---------------------------------------------------------------------------

    def _selectable(self, on: date | None, include_projected: bool, exclude_delivery_risk: bool):
        day = on or self.reference_date
        return [e for e in self.entries
                if (include_projected or not e.projected)
                and (e.status_on(day) in _SELECTABLE or (include_projected and e.projected
                                                         and e.status_on(day) is ListingStatus.PROJECTED))
                and not (exclude_delivery_risk and in_delivery_risk(e.instrument, day))]

    def nth(self, n: int, *, on: date | None = None, include_projected: bool = False,
            exclude_delivery_risk: bool = False) -> FuturesInstrument:
        """The ``n``-th live contract on ``on`` (1 is the front month)."""
        if type(n) is not int or n < 1:
            raise FuturesValidationError("n counts from 1 (the front contract)")
        live = self._selectable(on, include_projected, exclude_delivery_risk)
        if len(live) < n:
            raise FuturesValidationError(f"The chain has {len(live)} live contracts on {on or self.reference_date}")
        return live[n - 1].instrument

    def front(self, *, on: date | None = None, include_projected: bool = False,
              exclude_delivery_risk: bool = False) -> FuturesInstrument:
        return self.nth(1, on=on, include_projected=include_projected, exclude_delivery_risk=exclude_delivery_risk)

    def nearest(self, target: date, *, on: date | None = None, include_projected: bool = False) -> FuturesInstrument:
        """The live contract whose period starts nearest ``target`` (the earlier one on a tie)."""
        live = self._selectable(on, include_projected, False)
        if not live:
            raise FuturesValidationError("The chain has no live contract")
        return min(live, key=lambda e: (abs((e.instrument.maturity.start - target).days),
                                        e.instrument.maturity.start)).instrument

    def most_liquid(self, activity: Mapping, *, on: date | None = None) -> FuturesInstrument:
        """The live contract with the most ``activity`` (instrument id → volume or open interest).

        Activity is supplied, never inferred; contracts without a value are
        skipped, and the earlier contract wins a tie.
        """
        live = [e for e in self._selectable(on, False, False) if e.instrument.instrument_id in activity]
        if not live:
            raise FuturesValidationError("No live contract has supplied activity")
        return max(live, key=lambda e: (activity[e.instrument.instrument_id],
                                        -e.instrument.maturity.start.toordinal())).instrument

    def missing_months(self) -> tuple[YearMonth, ...]:
        """Calendar months between the first and last monthly contracts with no contract listed."""
        months = sorted({e.instrument.maturity.contract_month for e in self.entries
                         if e.instrument.maturity.maturity_type is MaturityType.MONTHLY})
        if len(months) < 2:
            return ()
        present, gaps = set(months), []
        year, month = months[0].year, months[0].month
        while (year, month) < (months[-1].year, months[-1].month):
            if YearMonth(year, month) not in present:
                gaps.append(YearMonth(year, month))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return tuple(gaps)


def chain_from_source(series: ProductSeries, source, *, reference_date: date, as_of: datetime,
                      lifecycle_for: Callable, policy=None) -> FuturesChain:
    """The chain of ``series`` from a core contract cycle (or cycle id) or listing ledger, as of ``as_of``.

    ``lifecycle_for(maturity)`` supplies each contract's lifecycle. The core
    decides which maturities are listed; this only converts them.
    """
    options = {} if policy is None else {"policy": policy}
    if isinstance(source, ListingLedger):
        tenors = get_contract_chain_as_of(source, reference_date=reference_date, as_of=as_of, **options)
        listings = {item.tenor: item for item in get_listed_contracts_as_of(source, as_of,
                                                                            reference_date=reference_date)}
        items = [listings.get(t, t) for t in tenors]
    else:
        items = get_contract_chain_as_of(source, reference_date=reference_date, as_of=as_of, as_listings=True,
                                         **options)
    entries = []
    kind = series.product.maturity_type
    for item in items:
        listing = item if isinstance(item, ContractListing) else None
        tenor = listing.tenor if listing else item
        maturity = maturity_for_tenor(tenor, kind)
        projected = bool(listing and listing.is_projected)
        status = ListingStatus.PROJECTED if projected else (
            _CYCLE_STATUS.get(listing.status, ListingStatus.LISTED) if listing else ListingStatus.LISTED)
        entries.append(ChainEntry(instrument=series.instrument(maturity, lifecycle_for, as_of=as_of),
                                  status=status, projected=projected, listing=listing))
    return FuturesChain(product_id=str(series.product.product_id), reference_date=reference_date, as_of=as_of,
                        entries=tuple(entries))


def chain_from_listings(series: ProductSeries, *, reference_date: date, lifecycle_for: Callable,
                        listings: ListedContractSeries | None = None, include_projected: bool = True,
                        as_of: datetime | None = None) -> FuturesChain:
    """The chain of ``series`` from a core ``ListedContractSeries``.

    Confirmed and projected listings come from the series' own views and
    stay apart (projected entries can be dropped with
    ``include_projected=False``). Contracts delisted by ``reference_date``
    and records published after ``as_of`` are left out.
    """
    listed = listings or series.listings
    if listed is None:
        raise FuturesValidationError("Supply the listing series")
    kind = series.product.maturity_type
    records = (*listed.confirmed_listings, *(listed.projected_listings if include_projected else ()))
    entries = []
    for record in records:
        if as_of is not None and record.published_at is not None and record.published_at.value > as_of:
            continue
        projected = not record.is_confirmed
        if record.delisting_date is not None and reference_date >= record.delisting_date:
            continue
        if record.prompt_date is not None:
            maturity = maturity_for_tenor(record.prompt_date, kind)
        elif record.contract_month is not None:
            maturity = maturity_for_tenor(record.contract_month, kind)
        else:
            raise FuturesValidationError(f"Listing {record.listing_id} gives no contract month or prompt date")
        status = ListingStatus.PROJECTED if projected else _RECORD_STATUS.get(record.status, ListingStatus.LISTED)
        instrument = series.product.create_instrument(
            maturity=maturity, lifecycle=lifecycle_for(maturity), instrument_id=record.instrument_id,
            specification=series.specification_for(maturity, as_of=as_of))
        entries.append(ChainEntry(instrument=instrument, status=status, projected=projected, listing=record))
    return FuturesChain(product_id=str(series.product.product_id), reference_date=reference_date, as_of=as_of,
                        entries=tuple(entries))

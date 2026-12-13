"""Immutable listed contract series separating projected, confirmed, active, suspended, and delisted instruments."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from ...specifications.identifiers import InstrumentId, ProductId
from .types import ListingRecord, ListingStatus

__all__ = ("ListedContractSeries",)


@dataclass(frozen=True, slots=True)
class ListedContractSeries:
    """Immutable deterministic collection of :class:`ListingRecord`s for one product."""

    product_id: ProductId
    records: tuple[ListingRecord, ...] = ()

    def __post_init__(self) -> None:
        pid = ProductId(self.product_id)
        object.__setattr__(self, "product_id", pid)
        recs = tuple(self.records)
        seen: set[InstrumentId] = set()
        for r in recs:
            if not isinstance(r, ListingRecord):
                raise TypeError("records must contain ListingRecord instances")
            if r.product_id != pid:
                raise ValueError(f"ListingRecord {r.listing_id!r} targets product {r.product_id!r}, expected {pid!r}")
            if r.instrument_id in seen:
                raise ValueError(f"Duplicate instrument_id {r.instrument_id!r} in ListedContractSeries")
            seen.add(r.instrument_id)
        ordered = tuple(sorted(recs, key=lambda r: (str(r.instrument_id), str(r.listing_id))))
        object.__setattr__(self, "records", ordered)

    @property
    def projected_listings(self) -> tuple[ListingRecord, ...]:
        return tuple(r for r in self.records if not r.is_confirmed)

    @property
    def confirmed_listings(self) -> tuple[ListingRecord, ...]:
        return tuple(r for r in self.records if r.is_confirmed)

    @property
    def active_listings(self) -> tuple[ListingRecord, ...]:
        return tuple(r for r in self.records if r.status.is_trade_eligible_status)

    @property
    def suspended_listings(self) -> tuple[ListingRecord, ...]:
        return tuple(r for r in self.records if r.status is ListingStatus.SUSPENDED)

    @property
    def delisted_listings(self) -> tuple[ListingRecord, ...]:
        return tuple(r for r in self.records if r.status is ListingStatus.DELISTED)

    def get(self, instrument_id: InstrumentId | str) -> ListingRecord | None:
        target = InstrumentId(instrument_id)
        for r in self.records:
            if r.instrument_id == target:
                return r
        return None

    def with_record(self, record: ListingRecord, *, replace_existing: bool = True) -> ListedContractSeries:
        if not isinstance(record, ListingRecord):
            raise TypeError("record must be a ListingRecord")
        if replace_existing:
            kept = [r for r in self.records if r.instrument_id != record.instrument_id]
        else:
            kept = list(self.records)
        kept.append(record)
        return ListedContractSeries(product_id=self.product_id, records=tuple(kept))

    def active_on(self, as_of_date: date) -> tuple[ListingRecord, ...]:
        if type(as_of_date) is not date:
            raise TypeError("as_of_date must be an exact civil date")
        out: list[ListingRecord] = []
        for r in self.records:
            if not r.is_confirmed or not r.status.is_trade_eligible_status:
                continue
            if r.first_trade_date is not None and as_of_date < r.first_trade_date:
                continue
            if r.delisting_date is not None and as_of_date >= r.delisting_date:
                continue
            out.append(r)
        return tuple(out)

"""A product's listed series: which specification version each maturity carries.

An exchange applies a specification change only to the maturities it names,
either explicitly or "from maturity X onwards". Maturities it does not name
keep their earlier version, so an amended rulebook never silently rewrites a
contract that is already trading. :class:`ProductSeries` creates each listed
contract with the right version, and reads the core
``ListedContractSeries`` for listing status where one is supplied.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from ...lifecycle.listings.contract_series import ListedContractSeries
from ...lifecycle.listings.types import ListingRecord
from ..base import FuturesInstrument, FuturesProduct
from ..exceptions import FuturesValidationError
from ..references import SpecificationReference
from ..types import FuturesMaturity

__all__ = ["ProductSeries", "SpecificationChange", "SpecificationSchedule"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecificationChange:
    """A new specification version and the maturities the exchange applies it to.

    Give ``maturities`` (maturity names, e.g. ``2028-01``) or
    ``from_maturity`` (that maturity and every later one), not both.
    ``announced_at`` is when the change became known; a change announced
    after a point-in-time query is invisible to it.
    """

    specification: SpecificationReference
    maturities: tuple[str, ...] = ()
    from_maturity: FuturesMaturity | None = None
    announced_at: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.specification, SpecificationReference):
            raise FuturesValidationError("A specification change names a SpecificationReference")
        object.__setattr__(self, "maturities", tuple(self.maturities))
        if bool(self.maturities) == (self.from_maturity is not None):
            raise FuturesValidationError("Name the maturities, or the first maturity, the change applies to")
        if self.from_maturity is not None and not isinstance(self.from_maturity, FuturesMaturity):
            raise FuturesValidationError("from_maturity is a FuturesMaturity")
        if self.announced_at is not None and (not isinstance(self.announced_at, datetime)
                                              or self.announced_at.utcoffset() is None):
            raise FuturesValidationError("announced_at is a timezone-aware datetime")

    def applies_to(self, maturity: FuturesMaturity) -> bool:
        if self.maturities:
            return maturity.name in self.maturities
        return maturity.start >= self.from_maturity.start


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecificationSchedule:
    """The base specification and its later changes, in announcement order."""

    base: SpecificationReference
    changes: tuple[SpecificationChange, ...] = ()

    def __post_init__(self):
        if not isinstance(self.base, SpecificationReference):
            raise FuturesValidationError("The base specification is a SpecificationReference")
        changes = tuple(self.changes)
        if not all(isinstance(c, SpecificationChange) for c in changes):
            raise FuturesValidationError("changes are SpecificationChange records")
        object.__setattr__(self, "changes", changes)

    def for_maturity(self, maturity: FuturesMaturity, *, as_of: datetime | None = None) -> SpecificationReference:
        """The version ``maturity`` carries, as known at ``as_of`` (the last applicable change wins)."""
        spec = self.base
        for change in self.changes:
            if as_of is not None and change.announced_at is not None and change.announced_at > as_of:
                continue
            if change.applies_to(maturity):
                spec = change.specification
        return spec


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductSeries:
    """A product, its specification schedule and (optionally) its core listing series."""

    product: FuturesProduct
    specifications: SpecificationSchedule | None = None
    listings: ListedContractSeries | None = None

    def __post_init__(self):
        if not isinstance(self.product, FuturesProduct):
            raise FuturesValidationError("A series belongs to a FuturesProduct")
        if self.specifications is not None and not isinstance(self.specifications, SpecificationSchedule):
            raise FuturesValidationError("specifications is a SpecificationSchedule")
        if self.listings is not None:
            if not isinstance(self.listings, ListedContractSeries):
                raise FuturesValidationError("listings is a core ListedContractSeries")
            if self.listings.product_id != self.product.product_id:
                raise FuturesValidationError(f"The listing series is for {self.listings.product_id}")

    def specification_for(self, maturity: FuturesMaturity, *, as_of: datetime | None = None
                          ) -> SpecificationReference:
        if self.specifications is None:
            return self.product.specification
        return self.specifications.for_maturity(maturity, as_of=as_of)

    def listing_for(self, maturity: FuturesMaturity) -> ListingRecord | None:
        """The core listing record of ``maturity`` (by prompt date or contract month), if any."""
        if self.listings is None:
            return None
        for record in self.listings.records:
            if record.prompt_date is not None and maturity.start == maturity.end == record.prompt_date:
                return record
            if record.prompt_date is None and record.contract_month is not None \
                    and record.contract_month == maturity.contract_month:
                return record
        return None

    def instrument(self, maturity: FuturesMaturity, lifecycle_for: Callable, *, as_of: datetime | None = None,
                   instrument_id=None, **overrides) -> FuturesInstrument:
        """The listed contract of ``maturity`` with the specification version it carries.

        ``lifecycle_for(maturity)`` supplies its contract lifecycle (from the
        core lifecycle engine or a supplied record).
        """
        record = self.listing_for(maturity)
        return self.product.create_instrument(
            maturity=maturity, lifecycle=lifecycle_for(maturity),
            instrument_id=instrument_id or (record.instrument_id if record else None),
            specification=self.specification_for(maturity, as_of=as_of), **overrides)

    def instruments(self, maturities: Iterable[FuturesMaturity], lifecycle_for: Callable, *,
                    as_of: datetime | None = None) -> tuple[FuturesInstrument, ...]:
        return tuple(self.instrument(m, lifecycle_for, as_of=as_of) for m in sorted(maturities))

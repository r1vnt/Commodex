"""Exposure by delivery period and by commodity.

Contracts of different sizes (mini, standard, micro) combine by physical
quantity, never by contract count: the contract counts stay listed per
instrument. Quantities in different units are combined only into a stated
target unit by an exact unit change; otherwise each unit is its own bucket.

Long and short are reported separately. Netting happens only when the
caller asks for it, within one delivery period (``net=True``) or across
periods (:func:`commodity_totals` with ``net=True``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...base.support import physical
from ..exceptions import InvalidFuturesQuantityError
from .contracts import ExposureKind, FuturesExposure

__all__ = ["CommodityTotal", "MaturityBucket", "by_maturity", "commodity_totals", "physical_quantity"]


def physical_quantity(exposure: FuturesExposure, unit: str | None) -> tuple[Decimal, str, bool]:
    """``exposure``'s quantity in ``unit`` (its own unit when None), and whether the change was exact."""
    if unit is None or unit == exposure.unit:
        return exposure.quantity, exposure.unit, True
    factor, exact = physical.unit_factor(exposure.unit, unit, error=InvalidFuturesQuantityError)
    return exposure.quantity * factor, unit, exact


@dataclass(frozen=True, slots=True, kw_only=True)
class MaturityBucket:
    """All exposure of one kind, commodity and delivery period."""

    kind: ExposureKind
    commodity_id: str
    delivery_start: date
    delivery_end: date
    unit: str
    long_quantity: Decimal
    short_quantity: Decimal  # negative or zero
    contracts_by_instrument: Mapping[str, int]  # signed net contracts per instrument; never summed across sizes
    exact: bool = True
    net_quantity: Decimal | None = None  # only when netting was asked for

    @property
    def gross_quantity(self) -> Decimal:
        return self.long_quantity - self.short_quantity


def by_maturity(exposures: Iterable[FuturesExposure], *, unit: str | None = None,
                net: bool = False) -> tuple[MaturityBucket, ...]:
    """Exposure grouped by kind, commodity and delivery period, ordered deterministically."""
    groups: dict[tuple, list] = defaultdict(list)
    for e in exposures:
        quantity, bucket_unit, exact = physical_quantity(e, unit)
        groups[(e.kind, e.commodity_id, e.delivery_start, e.delivery_end, bucket_unit)].append((e, quantity, exact))
    buckets = []
    for (kind, commodity, start, end, bucket_unit), items in sorted(groups.items(), key=lambda kv: (
            kv[0][1], kv[0][2], kv[0][3], kv[0][4], kv[0][0].value)):
        long = sum((q for _, q, _ in items if q > 0), Decimal(0))
        short = sum((q for _, q, _ in items if q < 0), Decimal(0))
        contracts: dict[str, int] = defaultdict(int)
        for e, _, _ in items:
            contracts[e.instrument_id] += e.contracts
        buckets.append(MaturityBucket(
            kind=kind, commodity_id=commodity, delivery_start=start, delivery_end=end, unit=bucket_unit,
            long_quantity=long, short_quantity=short, exact=all(x for _, _, x in items),
            contracts_by_instrument=MappingProxyType(dict(sorted(contracts.items()))),
            net_quantity=long + short if net else None))
    return tuple(buckets)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityTotal:
    """All exposure of one kind and commodity across delivery periods."""

    kind: ExposureKind
    commodity_id: str
    unit: str
    long_quantity: Decimal
    short_quantity: Decimal
    periods: int
    net_quantity: Decimal | None = None  # only when netting across periods was asked for


def commodity_totals(exposures: Iterable[FuturesExposure], *, unit: str | None = None,
                     net: bool = False) -> tuple[CommodityTotal, ...]:
    """Gross long and short per commodity; ``net=True`` also nets long and short across maturities."""
    totals = []
    groups: dict[tuple, list[MaturityBucket]] = defaultdict(list)
    for bucket in by_maturity(exposures, unit=unit):
        groups[(bucket.kind, bucket.commodity_id, bucket.unit)].append(bucket)
    for (kind, commodity, bucket_unit), buckets in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][2],
                                                                                          kv[0][0].value)):
        long = sum((b.long_quantity for b in buckets), Decimal(0))
        short = sum((b.short_quantity for b in buckets), Decimal(0))
        totals.append(CommodityTotal(kind=kind, commodity_id=commodity, unit=bucket_unit, long_quantity=long,
                                     short_quantity=short, periods=len(buckets),
                                     net_quantity=long + short if net else None))
    return tuple(totals)

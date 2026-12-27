"""Identities for swaps, legs, periods, fixing groups, packages and netting sets.

Instrument and product identities are the shared specification identifiers,
legs use the shared ``LegId`` and trades the shared cash-flow ``TradeId``, so a
swap record joins every other layer without translation.
"""

from __future__ import annotations

from ..base.types import InstrumentVersion, LegId
from ..cashflows.identifiers import CurrencyCode, TradeId
from ..specifications.identifiers import (
    CommodityId,
    InstrumentId,
    ProductId,
    _Identifier,
)

__all__ = [
    "CommodityId",
    "CurrencyCode",
    "FeatureId",
    "FeeId",
    "FixingGroupId",
    "InstrumentId",
    "InstrumentVersion",
    "LegId",
    "NettingSetId",
    "PackageId",
    "PeriodId",
    "ProductId",
    "TradeId",
    "period_id_for",
]


class PeriodId(_Identifier):
    """One calculation period of one leg, e.g. ``FLOAT:2027-01``."""

    __slots__ = ()


class FixingGroupId(_Identifier):
    """Fixings observed together for one period (one benchmark over one window)."""

    __slots__ = ()


class PackageId(_Identifier):
    """Several swaps agreed together."""

    __slots__ = ()


class NettingSetId(_Identifier):
    """The set of transactions that net under one agreement."""

    __slots__ = ()


class FeeId(_Identifier):
    __slots__ = ()


class FeatureId(_Identifier):
    __slots__ = ()


def period_id_for(leg_id: LegId | str, index: int) -> PeriodId:
    """The stable id of a leg's ``index``-th period (zero-based), e.g. ``FIXED:003``.

    It is built from the position, not the dates, so an amendment that moves a
    period's dates keeps its identity.
    """
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError(f"A period index is a non-negative int (got {index!r})")
    return PeriodId(f"{leg_id}:{index:03d}")

"""Outstanding settlement and lifecycle obligation queries (Section 23.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import TypeAlias

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.settlement.types import (
    CashObligation,
    PhysicalObligation,
    SettlementObligation,
)
from ...specifications.identifiers import InstrumentId
from ..base import BaseLifecycle
from ..settlement.types import SettlementState
from ..types import TemporalPoint, _temporal_point

__all__ = (
    "ObligationSource",
    "OutstandingObligationsSummary",
    "get_outstanding_obligations",
    "get_outstanding_cash_obligations",
    "get_outstanding_physical_obligations",
    "get_overdue_obligations",
    "summarize_outstanding_obligations",
)

ObligationSource: TypeAlias = (
    BaseLifecycle | SettlementState | Iterable[SettlementObligation]
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OutstandingObligationsSummary:
    """Consolidated view of outstanding monetary, physical, and lifecycle obligations."""

    instrument_id: InstrumentId | None
    cash_obligations: tuple[CashObligation, ...]
    physical_obligations: tuple[PhysicalObligation, ...]
    other_obligations: tuple[object, ...]
    overdue_obligations: tuple[SettlementObligation, ...]
    total_outstanding_count: int
    as_of: TemporalPoint | None = None


def get_outstanding_obligations(source: ObligationSource) -> tuple[object, ...]:
    """Return all undischarged obligations from a lifecycle, settlement state, or obligation collection."""
    if isinstance(source, BaseLifecycle):
        return source.get_outstanding_obligations()
    if isinstance(source, SettlementState):
        return source.outstanding_obligations()
    return tuple(source)


def get_outstanding_cash_obligations(
    source: ObligationSource,
    *,
    currency: str | None = None,
) -> tuple[CashObligation, ...]:
    """Return outstanding typed :class:`CashObligation` items (optionally filtered by currency)."""
    out = [ob for ob in get_outstanding_obligations(source) if isinstance(ob, CashObligation)]
    if currency is not None:
        cur = currency.strip().upper()
        out = [ob for ob in out if ob.currency.upper() == cur]
    return tuple(out)


def get_outstanding_physical_obligations(
    source: ObligationSource,
    *,
    commodity_id: str | None = None,
) -> tuple[PhysicalObligation, ...]:
    """Return outstanding typed :class:`PhysicalObligation` items (optionally filtered by commodity)."""
    out = [ob for ob in get_outstanding_obligations(source) if isinstance(ob, PhysicalObligation)]
    if commodity_id is not None:
        cid = commodity_id.strip().upper()
        out = [ob for ob in out if ob.commodity_id.upper() == cid]
    return tuple(out)


def get_overdue_obligations(
    source: ObligationSource,
    *,
    as_of: date | datetime | UTCTimestamp,
) -> tuple[SettlementObligation, ...]:
    """Return outstanding :class:`SettlementObligation` items whose ``due_date`` precedes ``as_of``."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    ref_day = ref if type(ref) is date else ref.value.date()
    return tuple(
        ob
        for ob in get_outstanding_obligations(source)
        if isinstance(ob, SettlementObligation) and ob.due_date < ref_day
    )


def summarize_outstanding_obligations(
    source: ObligationSource,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> OutstandingObligationsSummary:
    """Build a structured :class:`OutstandingObligationsSummary` for risk/operations reporting."""
    inst: InstrumentId | None = None
    if isinstance(source, (BaseLifecycle, SettlementState)):
        inst = source.instrument_id

    all_obs = get_outstanding_obligations(source)
    cash = tuple(ob for ob in all_obs if isinstance(ob, CashObligation))
    phys = tuple(ob for ob in all_obs if isinstance(ob, PhysicalObligation))
    other = tuple(ob for ob in all_obs if not isinstance(ob, (CashObligation, PhysicalObligation)))
    ref = _temporal_point(as_of, "as_of")
    overdue = get_overdue_obligations(all_obs, as_of=ref) if ref is not None else ()  # type: ignore[arg-type]

    return OutstandingObligationsSummary(
        instrument_id=inst,
        cash_obligations=cash,
        physical_obligations=phys,
        other_obligations=other,
        overdue_obligations=overdue,
        total_outstanding_count=len(all_obs),
        as_of=ref,
    )

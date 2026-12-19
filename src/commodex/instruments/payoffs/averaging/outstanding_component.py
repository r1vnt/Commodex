"""Outstanding averaging component reusing observables.fixings.remaining (Section 9.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...observables.fixings.fixing_series import FixingSeries
from ...observables.fixings.remaining import (
    get_pending_fixings,
    get_remaining_fixings,
    get_remaining_weight,
    get_remaining_weight_total,
)

__all__ = (
    "OutstandingAverageComponent",
    "extract_outstanding_component",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OutstandingAverageComponent:
    """Unresolved (missing / pending / rejected) component of an averaging schedule (Section 9.4)."""

    outstanding_requirements: tuple[str, ...]
    outstanding_weight: Decimal
    outstanding_weight_fraction: Decimal
    remaining_count: int
    pending_count: int
    missing_or_rejected_count: int


def extract_outstanding_component(series: FixingSeries) -> OutstandingAverageComponent:
    """Extract outstanding requirement IDs and unfixed weight from a :class:`FixingSeries`."""
    if not isinstance(series, FixingSeries):
        raise TypeError(f"Expected FixingSeries (got {type(series).__name__})")

    remaining = get_remaining_fixings(series)
    pending = get_pending_fixings(series)
    req_ids = tuple(req.requirement_id for req in remaining)
    return OutstandingAverageComponent(
        outstanding_requirements=req_ids,
        outstanding_weight=get_remaining_weight_total(series),
        outstanding_weight_fraction=get_remaining_weight(series),
        remaining_count=len(remaining),
        pending_count=len(pending),
        missing_or_rejected_count=len(remaining) - len(pending),
    )

"""Pending and remaining (outstanding) fixing queries and remaining weight calculation (Section 30.4)."""

from __future__ import annotations

from decimal import Decimal

from .fixing_requirement import FixingRequirement
from .fixing_series import FixingSeries

__all__ = (
    "get_pending_fixings",
    "get_remaining_fixings",
    "get_remaining_weight_total",
    "get_remaining_weight",
)

_ZERO = Decimal("0")


def get_pending_fixings(series: FixingSeries) -> tuple[FixingRequirement, ...]:
    """Return all :class:`FixingRequirement` items not yet due as of ``series.as_of``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(entry.requirement for entry in series.entries if entry.is_pending)


def get_remaining_fixings(series: FixingSeries) -> tuple[FixingRequirement, ...]:
    """Return all outstanding (unaccepted) :class:`FixingRequirement` items (pending, missing, or rejected)."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return tuple(entry.requirement for entry in series.entries if not entry.is_accepted)


def get_remaining_weight_total(series: FixingSeries) -> Decimal:
    """Return exact unnormalised sum of weights for outstanding fixings (``sum_{j in U} w_j``)."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return sum((entry.requirement.weight for entry in series.entries if not entry.is_accepted), _ZERO)


def get_remaining_weight(series: FixingSeries) -> Decimal:
    """Return exact remaining weight fraction ``sum_{j in U} w_j / sum_all w_i`` in ``[0, 1]``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    total_w = series.total_weight
    if total_w <= _ZERO:
        return _ZERO
    return get_remaining_weight_total(series) / total_w

"""Realised fixing weights, weighted sums, and known averages (Section 30.2, 30.3 & 30.4)."""

from __future__ import annotations

from decimal import Decimal

from .fixing_series import FixingSeries

__all__ = (
    "get_realised_weight_total",
    "get_realised_weight",
    "get_realised_weighted_sum",
    "get_known_average",
)

_ZERO = Decimal("0")


def get_realised_weight_total(series: FixingSeries) -> Decimal:
    """Return exact unnormalised sum of weights for accepted fixings (``sum_{i in K} w_i``)."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return sum((entry.requirement.weight for entry in series.entries if entry.is_accepted), _ZERO)


def get_realised_weight(series: FixingSeries) -> Decimal:
    """Return exact realised weight fraction ``sum_{i in K} w_i / sum_all w_i`` in ``[0, 1]``.

    Note: for weighted Asian structures this may differ substantially from ``accepted_count / expected_count``.
    """
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    total_w = series.total_weight
    if total_w <= _ZERO:
        return _ZERO
    return get_realised_weight_total(series) / total_w


def get_realised_weighted_sum(series: FixingSeries) -> Decimal:
    """Return exact weighted sum of known accepted fixings ``sum_{i in K} w_i * S_i``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    return sum(
        (
            entry.requirement.weight * entry.accepted_record.value
            for entry in series.entries
            if entry.is_accepted and entry.accepted_record is not None
        ),
        _ZERO,
    )


def get_known_average(series: FixingSeries) -> Decimal | None:
    """Return weighted average of known accepted fixings ``(sum_{i in K} w_i * S_i) / (sum_{i in K} w_i)``."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    w_known = get_realised_weight_total(series)
    if w_known <= _ZERO:
        return None
    return get_realised_weighted_sum(series) / w_known

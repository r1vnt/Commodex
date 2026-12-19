"""Deterministic index period-return and escalation-ratio calculations (Section 10)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from .types import IndexObservation, IndexOriginKind, IndexReturnObservation

__all__ = (
    "IndexReturnObservation",
    "compute_index_return",
    "compute_period_returns",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def compute_index_return(
    start: IndexObservation,
    end: IndexObservation,
    *,
    allow_methodology_change: bool = False,
    allow_base_mismatch: bool = False,
) -> IndexReturnObservation:
    """Compute exact ``(end.level - start.level) / start.level`` and escalation ratio ``end.level / start.level``.

    Guards against silently computing returns across mismatched index IDs, base periods,
    base values, currency treatments, or methodology versions.
    """
    if not isinstance(start, IndexObservation) or not isinstance(end, IndexObservation):
        raise TypeError("start and end must be IndexObservation instances")
    if start.index_id != end.index_id:
        raise ValueError(f"Cannot compute return across different indices ({start.index_id!r} vs {end.index_id!r})")
    if end.reference_date < start.reference_date:
        raise ValueError(
            f"End reference_date ({end.reference_date}) precedes start reference_date ({start.reference_date})"
        )
    if not allow_methodology_change and start.methodology_version != end.methodology_version:
        raise ValueError(
            f"Methodology version mismatch ({start.methodology_version!r} vs {end.methodology_version!r}); "
            "pass allow_methodology_change=True to override explicitly"
        )
    if not allow_base_mismatch and (
        start.base_period != end.base_period or start.base_value != end.base_value
    ):
        raise ValueError(
            f"Base period/value mismatch ({start.base_period!r}={start.base_value} vs "
            f"{end.base_period!r}={end.base_value}); rebase onto a common base first"
        )
    if start.currency != end.currency or start.currency_treatment is not end.currency_treatment:
        raise ValueError(
            f"Currency treatment mismatch ({start.currency}/{start.currency_treatment.value} vs "
            f"{end.currency}/{end.currency_treatment.value})"
        )
    if start.level == _ZERO:
        raise ValueError("Cannot compute index return from a zero starting level")

    ratio = end.level / start.level
    simple_ret = (end.level - start.level) / start.level
    return IndexReturnObservation(
        index_id=end.index_id,
        methodology_version=end.methodology_version,
        start_date=start.reference_date,
        end_date=end.reference_date,
        start_level=start.level,
        end_level=end.level,
        simple_return=simple_ret,
        ratio=ratio,
        return_type=end.return_type,
        currency=end.currency,
        currency_treatment=end.currency_treatment,
        origin_kind=IndexOriginKind.INTERNALLY_CALCULATED,
    )


def compute_period_returns(
    observations: Sequence[IndexObservation],
    *,
    allow_methodology_change: bool = False,
) -> tuple[IndexReturnObservation, ...]:
    """Compute consecutive period returns over a chronological sequence of :class:`IndexObservation`."""
    ordered = sorted(observations, key=lambda o: o.reference_date)
    if len(ordered) < 2:
        return ()
    return tuple(
        compute_index_return(
            ordered[i],
            ordered[i + 1],
            allow_methodology_change=allow_methodology_change,
        )
        for i in range(len(ordered) - 1)
    )

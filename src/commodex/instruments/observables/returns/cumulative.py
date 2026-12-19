"""Cumulative return compounding and additive aggregation across homogeneous periodic returns (Section 15.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from .types import ReturnObservation, ReturnType

__all__ = (
    "compute_cumulative_return",
    "compute_cumulative_series",
)

_ONE = Decimal("1")
_ZERO = Decimal("0")
_COMPOUNDED_TYPES = {ReturnType.SIMPLE, ReturnType.EXCESS_RETURN, ReturnType.TOTAL_RETURN}
_ADDITIVE_TYPES = {ReturnType.LOGARITHMIC, ReturnType.PRICE_DIFFERENCE, ReturnType.NORMALISED}


def _aggregate_homogeneous(observations: Sequence[ReturnObservation]) -> tuple[Decimal, ReturnType]:
    items = tuple(observations)
    if not items:
        raise ValueError("observations cannot be empty")
    if any(o.is_missing or o.value is None for o in items):
        raise ValueError("Cannot compound or aggregate a series containing missing return observations")
    rtypes = {o.return_type for o in items}
    if len(rtypes) != 1:
        raise ValueError(f"Cannot mix incompatible return types in cumulative calculation: {sorted(r.value for r in rtypes)}")
    rtype = next(iter(rtypes))
    ids = {o.observable_id for o in items}
    if len(ids) != 1:
        raise ValueError(f"Cannot accumulate returns across distinct observables: {sorted(ids)}")

    if rtype in _COMPOUNDED_TYPES:
        factor = _ONE
        for obs in items:
            assert obs.value is not None
            factor *= _ONE + obs.value
        return factor - _ONE, rtype

    if rtype in _ADDITIVE_TYPES:
        total = sum((obs.value for obs in items if obs.value is not None), _ZERO)
        return total, rtype

    if rtype is ReturnType.PERCENTAGE_CHANGE:
        factor = _ONE
        for obs in items:
            assert obs.value is not None
            factor *= _ONE + (obs.value / Decimal("100"))
        return (factor - _ONE) * Decimal("100"), rtype

    raise ValueError(f"Cumulative aggregation is not defined for return_type={rtype.value!r}")


def compute_cumulative_return(observations: Sequence[ReturnObservation]) -> ReturnObservation:
    """Aggregate a chronological sequence of homogeneous periodic :class:`ReturnObservation` records."""
    ordered = sorted(observations, key=lambda o: (o.start_date, o.end_date))
    total, base_type = _aggregate_homogeneous(ordered)
    first, last = ordered[0], ordered[-1]
    return ReturnObservation(
        observable_id=first.observable_id,
        return_type=ReturnType.CUMULATIVE,
        start_date=first.start_date,
        end_date=last.end_date,
        value=total,
        start_price=first.start_price,
        end_price=last.end_price,
        currency=last.currency,
        unit=last.unit,
        explicit_shift=first.explicit_shift,
        scale_reference=first.scale_reference,
        scale_label=first.scale_label,
        metadata={"source_return_type": base_type.value, "period_count": len(ordered)},
    )


def compute_cumulative_series(observations: Sequence[ReturnObservation]) -> tuple[ReturnObservation, ...]:
    """Return running cumulative :class:`ReturnObservation` at every step in ``observations``."""
    ordered = sorted(observations, key=lambda o: (o.start_date, o.end_date))
    if not ordered:
        return ()
    return tuple(compute_cumulative_return(ordered[: i + 1]) for i in range(len(ordered)))

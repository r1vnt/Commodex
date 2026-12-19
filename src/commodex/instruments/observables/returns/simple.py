"""Simple arithmetic returns ``P_t / P_{t-1} - 1`` with explicit negative-price protection (Section 15.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from .types import NegativePriceReturnPolicy, PricePoint, ReturnObservation, ReturnType

__all__ = (
    "compute_simple_return",
    "compute_simple_return_series",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_simple_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    start_price: Decimal | int | str,
    end_price: Decimal | int | str,
    policy: NegativePriceReturnPolicy | str = NegativePriceReturnPolicy.REQUIRE_POSITIVE_DENOMINATOR,
    explicit_shift: Decimal | int | str | None = None,
    currency: str | None = None,
    unit: str | None = None,
) -> ReturnObservation:
    """Compute simple return ``(P_t + s) / (P_{t-1} + s) - 1`` with strict negative-denominator guards.

    Never silently shifts negative commodity prices. Any shift must be supplied explicitly
    with ``policy=NegativePriceReturnPolicy.EXPLICIT_SHIFT``.
    """
    p0 = _dec(start_price, "start_price")
    p1 = _dec(end_price, "end_price")
    pol = NegativePriceReturnPolicy(str(policy).strip().lower())
    shift = _dec(explicit_shift, "explicit_shift") if explicit_shift is not None else None

    if pol is NegativePriceReturnPolicy.EXPLICIT_SHIFT:
        if shift is None:
            raise ValueError("EXPLICIT_SHIFT policy requires explicit_shift")
        adj0 = p0 + shift
        adj1 = p1 + shift
        if adj0 <= _ZERO:
            raise ValueError(
                f"Shifted denominator P_{{t-1}} + shift ({adj0}) must be strictly positive"
            )
        ret = (adj1 / adj0) - _ONE
    else:
        if shift is not None:
            raise ValueError("explicit_shift is only allowed when policy=NegativePriceReturnPolicy.EXPLICIT_SHIFT")
        if p0 == _ZERO:
            raise ValueError("Cannot compute simple return when starting price P_{t-1} is zero")
        if pol is NegativePriceReturnPolicy.REQUIRE_ALL_POSITIVE and (p0 <= _ZERO or p1 <= _ZERO):
            raise ValueError(
                f"Simple return requires strictly positive prices under REQUIRE_ALL_POSITIVE (got {p0} -> {p1})"
            )
        if pol is NegativePriceReturnPolicy.REQUIRE_POSITIVE_DENOMINATOR and p0 < _ZERO:
            raise ValueError(
                f"Simple return is economically misleading for negative denominator P_{{t-1}}={p0}; "
                "use compute_price_difference(), compute_normalised_return(), or an explicit shift/policy"
            )
        ret = (p1 / p0) - _ONE

    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.SIMPLE,
        start_date=start_date,
        end_date=end_date,
        value=ret,
        start_price=p0,
        end_price=p1,
        currency=currency,
        unit=unit,
        explicit_shift=shift,
        metadata={"policy": pol.value},
    )


def compute_simple_return_series(
    observable_id: str,
    points: Sequence[PricePoint],
    *,
    policy: NegativePriceReturnPolicy | str = NegativePriceReturnPolicy.REQUIRE_POSITIVE_DENOMINATOR,
    explicit_shift: Decimal | int | str | None = None,
) -> tuple[ReturnObservation, ...]:
    """Compute consecutive simple returns across a chronological sequence of :class:`PricePoint`."""
    ordered = sorted(points, key=lambda p: p.reference_date)
    if len(ordered) < 2:
        return ()
    results: list[ReturnObservation] = []
    for i in range(len(ordered) - 1):
        p0, p1 = ordered[i], ordered[i + 1]
        if p0.currency != p1.currency or p0.unit != p1.unit:
            raise ValueError(
                f"Inconsistent currency/unit between {p0.reference_date} ({p0.currency}/{p0.unit}) "
                f"and {p1.reference_date} ({p1.currency}/{p1.unit})"
            )
        results.append(
            compute_simple_return(
                observable_id,
                start_date=p0.reference_date,
                end_date=p1.reference_date,
                start_price=p0.value,
                end_price=p1.value,
                policy=policy,
                explicit_shift=explicit_shift,
                currency=p1.currency,
                unit=p1.unit,
            )
        )
    return tuple(results)

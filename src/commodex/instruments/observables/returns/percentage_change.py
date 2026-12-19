"""Percentage-change returns ``100 * (P_t / P_{t-1} - 1)`` with negative-denominator guards (Section 15.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .simple import compute_simple_return
from .types import NegativePriceReturnPolicy, ReturnObservation, ReturnType

__all__ = (
    "compute_percentage_change",
    "decimal_to_percentage_return",
    "percentage_to_decimal_return",
)

_HUNDRED = Decimal("100")


def decimal_to_percentage_return(decimal_return: Decimal | int | str) -> Decimal:
    if isinstance(decimal_return, (bool, float)):
        raise TypeError("decimal_return must be Decimal, int, or decimal string")
    d = decimal_return if isinstance(decimal_return, Decimal) else Decimal(str(decimal_return))
    return d * _HUNDRED


def percentage_to_decimal_return(pct_return: Decimal | int | str) -> Decimal:
    if isinstance(pct_return, (bool, float)):
        raise TypeError("pct_return must be Decimal, int, or decimal string")
    d = pct_return if isinstance(pct_return, Decimal) else Decimal(str(pct_return))
    return d / _HUNDRED


def compute_percentage_change(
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
    """Compute percentage change ``100 * (P_t / P_{t-1} - 1)`` with the same negative-price safeguards."""
    simple = compute_simple_return(
        observable_id,
        start_date=start_date,
        end_date=end_date,
        start_price=start_price,
        end_price=end_price,
        policy=policy,
        explicit_shift=explicit_shift,
        currency=currency,
        unit=unit,
    )
    assert simple.value is not None
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.PERCENTAGE_CHANGE,
        start_date=start_date,
        end_date=end_date,
        value=simple.value * _HUNDRED,
        start_price=simple.start_price,
        end_price=simple.end_price,
        currency=currency,
        unit=unit,
        explicit_shift=simple.explicit_shift,
        metadata={**dict(simple.metadata), "scale": "percent"},
    )

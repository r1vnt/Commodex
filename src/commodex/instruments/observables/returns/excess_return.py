"""Excess-return calculations under explicit contractual methodologies (Section 15.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from .types import ReturnObservation, ReturnType

__all__ = (
    "ExcessReturnMethodology",
    "compute_excess_return",
    "compute_futures_roll_excess_return",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class ExcessReturnMethodology(StrEnum):
    """Explicit contractual excess-return calculation method."""

    OVER_RISK_FREE = "over_risk_free"
    FUTURES_ROLL_RETURN = "futures_roll_return"
    PRICE_PLUS_ROLL_YIELD = "price_plus_roll_yield"
    CUSTOM = "custom"


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_excess_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    asset_return: Decimal | int | str,
    reference_return: Decimal | int | str = Decimal("0"),
    methodology: ExcessReturnMethodology | str = ExcessReturnMethodology.OVER_RISK_FREE,
    currency: str | None = None,
) -> ReturnObservation:
    """Compute excess return ``r_asset - r_reference`` (or ``r_asset + roll_yield`` under explicit methodology)."""
    r_a = _dec(asset_return, "asset_return")
    r_ref = _dec(reference_return, "reference_return")
    meth = ExcessReturnMethodology(str(methodology).strip().lower())
    val = (r_a + r_ref) if meth is ExcessReturnMethodology.PRICE_PLUS_ROLL_YIELD else (r_a - r_ref)
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.EXCESS_RETURN,
        start_date=start_date,
        end_date=end_date,
        value=val,
        currency=currency,
        metadata={
            "methodology": meth.value,
            "asset_return": str(r_a),
            "reference_return": str(r_ref),
        },
    )


def compute_futures_roll_excess_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    prev_front_price: Decimal | int | str,
    curr_front_price: Decimal | int | str,
    prev_next_price: Decimal | int | str | None = None,
    curr_next_price: Decimal | int | str | None = None,
    front_weight: Decimal | int | str = Decimal("1"),
    next_weight: Decimal | int | str = Decimal("0"),
    currency: str | None = None,
    unit: str | None = None,
) -> ReturnObservation:
    """Compute futures-linked excess return across weighted front/next contracts during a roll period."""
    pf0 = _dec(prev_front_price, "prev_front_price")
    pf1 = _dec(curr_front_price, "curr_front_price")
    wf = _dec(front_weight, "front_weight")
    wn = _dec(next_weight, "next_weight")
    if wf < _ZERO or wn < _ZERO or (wf + wn) == _ZERO:
        raise ValueError("Roll weights must be non-negative and not both zero")

    num = wf * pf1
    den = wf * pf0
    if wn > _ZERO:
        if prev_next_price is None or curr_next_price is None:
            raise ValueError("prev_next_price and curr_next_price are required when next_weight > 0")
        num += wn * _dec(curr_next_price, "curr_next_price")
        den += wn * _dec(prev_next_price, "prev_next_price")

    if den <= _ZERO:
        raise ValueError(f"Weighted starting futures value ({den}) must be strictly positive")

    val = (num / den) - _ONE
    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.EXCESS_RETURN,
        start_date=start_date,
        end_date=end_date,
        value=val,
        currency=currency,
        unit=unit,
        metadata={
            "methodology": ExcessReturnMethodology.FUTURES_ROLL_RETURN.value,
            "front_weight": str(wf),
            "next_weight": str(wn),
        },
    )

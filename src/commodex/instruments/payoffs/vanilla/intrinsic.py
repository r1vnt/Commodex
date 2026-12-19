"""Pure intrinsic value calculations, explicitly distinct from contractual exercise payoffs (Section 8.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import PayoffRight
from ..linear.base import _normalize_ccy, apply_quotation_scale, resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "IntrinsicValueResult",
    "call_intrinsic_per_unit",
    "put_intrinsic_per_unit",
    "call_intrinsic",
    "put_intrinsic",
    "spread_call_intrinsic",
    "spread_put_intrinsic",
    "compute_intrinsic_value",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class IntrinsicValueResult:
    """Pure mathematical intrinsic value (NOT a contractual exercise payoff — Section 8.3)."""

    right: PayoffRight
    settlement_price: Decimal
    strike_price: Decimal
    quantity: Decimal
    per_unit: Decimal
    total: Decimal
    is_in_the_money: bool
    currency: str
    note: str = "intrinsic_value_only_no_exercise_assumed"


def call_intrinsic_per_unit(settlement_price: Decimal | int | str, strike_price: Decimal | int | str) -> Decimal:
    """Per-unit call intrinsic value ``max(S - K, 0)`` supporting negative prices and negative strikes."""
    s = _exact_decimal(settlement_price, "settlement_price")
    k = _exact_decimal(strike_price, "strike_price")
    diff = s - k
    return diff if diff > Decimal("0") else Decimal("0")


def put_intrinsic_per_unit(settlement_price: Decimal | int | str, strike_price: Decimal | int | str) -> Decimal:
    """Per-unit put intrinsic value ``max(K - S, 0)`` supporting negative prices and negative strikes."""
    s = _exact_decimal(settlement_price, "settlement_price")
    k = _exact_decimal(strike_price, "strike_price")
    diff = k - s
    return diff if diff > Decimal("0") else Decimal("0")


def call_intrinsic(
    *,
    settlement_price: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
) -> IntrinsicValueResult:
    """Total call intrinsic value ``Q * max(S - K, 0)`` (pure intrinsic value, independent of exercise)."""
    s = _exact_decimal(settlement_price, "settlement_price")
    k = _exact_decimal(strike_price, "strike_price")
    q = _exact_decimal(quantity, "quantity")
    if q < Decimal("0"):
        raise ValueError(f"quantity must be >= 0 (got {q})")
    per_unit = call_intrinsic_per_unit(s, k)
    return IntrinsicValueResult(
        right=PayoffRight.CALL,
        settlement_price=s,
        strike_price=k,
        quantity=q,
        per_unit=per_unit,
        total=per_unit * q,
        is_in_the_money=(s > k),
        currency=_normalize_ccy(currency),
    )


def put_intrinsic(
    *,
    settlement_price: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
) -> IntrinsicValueResult:
    """Total put intrinsic value ``Q * max(K - S, 0)`` (pure intrinsic value, independent of exercise)."""
    s = _exact_decimal(settlement_price, "settlement_price")
    k = _exact_decimal(strike_price, "strike_price")
    q = _exact_decimal(quantity, "quantity")
    if q < Decimal("0"):
        raise ValueError(f"quantity must be >= 0 (got {q})")
    per_unit = put_intrinsic_per_unit(s, k)
    return IntrinsicValueResult(
        right=PayoffRight.PUT,
        settlement_price=s,
        strike_price=k,
        quantity=q,
        per_unit=per_unit,
        total=per_unit * q,
        is_in_the_money=(k > s),
        currency=_normalize_ccy(currency),
    )


def spread_call_intrinsic(
    *,
    price_1: Decimal | int | str,
    price_2: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    weight_1: Decimal | int | str = Decimal("1"),
    weight_2: Decimal | int | str = Decimal("1"),
) -> IntrinsicValueResult:
    """Spread call intrinsic value ``Q * max((w_1 * S_1 - w_2 * S_2) - K, 0)``."""
    spread = (
        _exact_decimal(weight_1, "weight_1") * _exact_decimal(price_1, "price_1")
        - _exact_decimal(weight_2, "weight_2") * _exact_decimal(price_2, "price_2")
    )
    return call_intrinsic(settlement_price=spread, strike_price=strike_price, quantity=quantity, currency=currency)


def spread_put_intrinsic(
    *,
    price_1: Decimal | int | str,
    price_2: Decimal | int | str,
    strike_price: Decimal | int | str,
    quantity: Decimal | int | str,
    currency: str,
    weight_1: Decimal | int | str = Decimal("1"),
    weight_2: Decimal | int | str = Decimal("1"),
) -> IntrinsicValueResult:
    """Spread put intrinsic value ``Q * max(K - (w_1 * S_1 - w_2 * S_2), 0)``."""
    spread = (
        _exact_decimal(weight_1, "weight_1") * _exact_decimal(price_1, "price_1")
        - _exact_decimal(weight_2, "weight_2") * _exact_decimal(price_2, "price_2")
    )
    return put_intrinsic(settlement_price=spread, strike_price=strike_price, quantity=quantity, currency=currency)


def compute_intrinsic_value(payoff: Any, context: Any) -> IntrinsicValueResult | None:
    """Compute pure mathematical intrinsic value for a vanilla option payoff WITHOUT requiring exercise."""
    s_val, ok_s = resolve_linear_input(context, payoff.reference_price_key, expected_unit=payoff.price_unit)
    k_val, ok_k = resolve_linear_input(
        context,
        getattr(payoff, "strike_reference", None),
        static_value=getattr(payoff, "strike_price", None),
        expected_unit=payoff.price_unit,
        is_parameter=True,
    )
    q_val, ok_q = resolve_linear_input(
        context,
        getattr(payoff, "quantity_reference", None),
        static_value=getattr(payoff, "quantity", None),
        expected_unit=payoff.quantity_unit,
    )
    if not (ok_s and ok_k and ok_q) or s_val is None or k_val is None or q_val is None:
        return None
    s_eff = apply_quotation_scale(s_val, payoff.quotation_scale)
    k_eff = apply_quotation_scale(k_val, payoff.quotation_scale)
    total_qty = q_val * payoff.contract_multiplier
    if payoff.right is PayoffRight.CALL:
        return call_intrinsic(settlement_price=s_eff, strike_price=k_eff, quantity=total_qty, currency=payoff.currency)
    return put_intrinsic(settlement_price=s_eff, strike_price=k_eff, quantity=total_qty, currency=payoff.currency)

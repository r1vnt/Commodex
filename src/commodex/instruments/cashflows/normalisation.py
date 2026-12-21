"""Canonical normalisation of currencies, identifiers, classifications, amounts, and cashflows."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import TypeVar

from .amounts import (
    AmountPrecisionPolicy,
    CashFlowAmount,
    KnownAmount,
    ZeroAmount,
)
from .base import CashFlow
from .enums import (
    CashFlowType,
    CustomCashFlowType,
    default_economic_purpose_for,
)
from .identifiers import CurrencyCode
from .money import Money, resolve_currency_unit
from .status import default_state_for

__all__ = (
    "normalise_currency",
    "normalise_identifier",
    "normalise_cashflow_type",
    "normalise_money_to_major",
    "normalise_cashflow",
)

_T = TypeVar("_T", bound=str)


def normalise_currency(token: str | CurrencyCode, *, allow_fractional: bool = False) -> str:
    """Normalise a currency code or fractional quotation unit via ``commodex.core.units``."""
    res = resolve_currency_unit(token)
    if res.is_fractional and not allow_fractional:
        return str(res.major_currency)
    return res.unit


def normalise_identifier(raw: str, id_cls: type[_T]) -> _T:
    """Strip surrounding whitespace and wrap into the target typed identifier class."""
    cleaned = str(raw).strip()
    if not cleaned:
        raise ValueError(f"Identifier for {id_cls.__name__} must be non-empty")
    return id_cls(cleaned)


def normalise_cashflow_type(value: CashFlowType | CustomCashFlowType | str) -> CashFlowType | CustomCashFlowType:
    """Standardise string or enum cashflow types into canonical :class:`CashFlowType` or :class:`CustomCashFlowType`."""
    if isinstance(value, (CashFlowType, CustomCashFlowType)):
        return value
    cleaned = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    try:
        return CashFlowType(cleaned)
    except ValueError:
        return CustomCashFlowType(code=cleaned)


def normalise_money_to_major(money: Money) -> Money:
    """Convert fractional currency :class:`Money` (e.g. ``250 GBp``) to its canonical major ISO currency (``2.50 GBP``)."""
    if not isinstance(money, Money):
        raise TypeError(f"Expected Money, got {type(money).__name__}")
    return money.to_major()


def normalise_cashflow(
    cashflow: CashFlow,
    *,
    precision_policy: AmountPrecisionPolicy | None = None,
    ensure_economic_purpose: bool = True,
    ensure_state: bool = True,
) -> CashFlow:
    """Return a canonically normalised :class:`CashFlow` preserving immutability and economic certainty."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")

    ep = cashflow.economic_purpose
    if ensure_economic_purpose and ep is None:
        ep = default_economic_purpose_for(cashflow.cashflow_type)

    st = cashflow.state
    if ensure_state and st is None:
        st = default_state_for(cashflow.status, certainty=cashflow.amount.certainty)

    amt: CashFlowAmount = cashflow.amount
    if precision_policy is not None and isinstance(amt, KnownAmount):
        rounded = precision_policy.apply(amt.value)
        if rounded == Decimal("0"):
            amt = ZeroAmount(
                currency=amt.currency,
                formula=amt.formula,
                payoff_reference=amt.payoff_reference,
                known_inputs=amt.known_inputs,
                precision_policy=precision_policy,
                provenance=amt.provenance,
            )
        else:
            amt = replace(amt, value=rounded, precision_policy=precision_policy)

    return replace(
        cashflow,
        amount=amt,
        economic_purpose=ep,
        state=st,
    )

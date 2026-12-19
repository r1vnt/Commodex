"""Explicit authorised currency conversion for cash settlement outcomes (Section 32)."""

from __future__ import annotations

from decimal import Decimal

from ....core.conventions.enums import RoundingMode
from ..linear.base import _normalize_ccy
from ..primitives.rounding import round_value
from ..primitives.types import _exact_decimal
from .cash import CashSettlementOutcome

__all__ = ("convert_cash_settlement_currency",)


def convert_cash_settlement_currency(
    outcome: CashSettlementOutcome,
    *,
    target_currency: str,
    fx_rate: Decimal,
    fx_reference: str | None = None,
    round_decimals: int | None = None,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> CashSettlementOutcome:
    """Convert a :class:`CashSettlementOutcome` into ``target_currency`` with full FX provenance."""
    if not isinstance(outcome, CashSettlementOutcome):
        raise TypeError("convert_cash_settlement_currency requires a CashSettlementOutcome")
    tgt = _normalize_ccy(target_currency, "target_currency")
    rate = _exact_decimal(fx_rate, "fx_rate")
    if rate <= Decimal("0"):
        raise ValueError(f"fx_rate must be strictly positive (got {rate})")
    converted = outcome.amount * rate
    if round_decimals is not None:
        converted = round_value(converted, decimals=round_decimals, rounding_mode=rounding_mode).value
    return CashSettlementOutcome(
        outcome_id=f"{outcome.outcome_id}:{tgt}",
        amount=converted,
        currency=tgt,
        direction=outcome.direction,
        leg_id=outcome.leg_id,
        event_reference=outcome.event_reference,
        timing_reference=outcome.timing_reference,
        settlement_convention_reference=outcome.settlement_convention_reference,
        payment_schedule_reference=outcome.payment_schedule_reference,
        fx_reference=fx_reference,
        fx_rate_applied=rate,
        diagnostics=outcome.diagnostics + (f"converted_from={outcome.currency}@{rate}",),
    )

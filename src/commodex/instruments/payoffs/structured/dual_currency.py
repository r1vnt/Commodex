"""Dual-currency structured payoff with conditional settlement-currency election (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("DualCurrencyPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class DualCurrencyPayoff(BaseStructuredPayoff):
    """Dual-currency deposit/note whose settlement currency switches when FX rate breaches ``conversion_strike``.

    When ``convert_when_below=True`` (default): if ``FX_spot < conversion_strike``, redeems in
    ``alternate_currency`` at ``notional * (1 + coupon_rate) / conversion_strike`` (or ``* conversion_strike``
    when ``multiply_on_conversion=True``); otherwise redeems in base ``currency``.
    """

    alternate_currency: str
    fx_rate_key: str
    conversion_strike: Decimal
    coupon_rate: Decimal = _ZERO
    convert_when_below: bool = True
    multiply_on_conversion: bool = True  # e.g. base USD -> alt EUR via USD/EUR quote: multiply; EUR/USD quote: divide

    def __post_init__(self) -> None:
        super().__post_init__()
        alt = _normalize_ccy(self.alternate_currency, "alternate_currency")
        if alt == self.currency:
            raise ValueError("alternate_currency must differ from base currency")
        object.__setattr__(self, "alternate_currency", alt)
        object.__setattr__(self, "fx_rate_key", _text(self.fx_rate_key, "fx_rate_key"))
        cs = _exact_decimal(self.conversion_strike, "conversion_strike")
        if cs <= _ZERO:
            raise ValueError("conversion_strike must be > 0")
        object.__setattr__(self, "conversion_strike", cs)
        cr = _exact_decimal(self.coupon_rate, "coupon_rate")
        if cr < _ZERO:
            raise ValueError("coupon_rate must be >= 0")
        object.__setattr__(self, "coupon_rate", cr)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.fx_rate_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:fx_rate",
                dependency_kind="fx_observable",
                target_reference=self.fx_rate_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        fx, ok = resolve_structured_value(context, self.fx_rate_key)
        if not ok or fx is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.fx_rate_key,),
            )

        base_redemption = self.notional * (Decimal("1") + self.coupon_rate)
        converted = (fx < self.conversion_strike) if self.convert_when_below else (fx > self.conversion_strike)
        if converted:
            settled_ccy = self.alternate_currency
            amt = base_redemption * self.conversion_strike if self.multiply_on_conversion else base_redemption / self.conversion_strike
        else:
            settled_ccy = self.currency
            amt = base_redemption

        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=settled_ccy
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=settled_ccy,
            unit=settled_ccy,
            diagnostics=(
                f"converted={converted}",
                f"settlement_currency={settled_ccy}",
                f"fx_observed={format(fx.normalize(), 'f')}",
            ),
        )

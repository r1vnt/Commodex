"""Principal-at-risk structured note with barrier-protected or geared downside exposure (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("PrincipalAtRiskPayoff",)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, kw_only=True)
class PrincipalAtRiskPayoff(BaseStructuredPayoff):
    """Principal-at-risk note: 100% principal unless downside barrier is breached, plus optional upside/coupon."""

    underlying_key: str
    initial_level: Decimal
    protection_barrier: Decimal  # Downside barrier (e.g. 0.70 * S_0); below this, principal is at risk
    buffer_style: bool = False  # False = full loss to S_T/S_0 below barrier; True = buffered loss beyond barrier
    upside_participation: Decimal = _ZERO
    fixed_coupon_rate: Decimal = _ZERO
    barrier_inclusive_safe: bool = True  # S_T >= protection_barrier keeps principal intact

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "underlying_key", _text(self.underlying_key, "underlying_key"))
        il = _exact_decimal(self.initial_level, "initial_level")
        pb = _exact_decimal(self.protection_barrier, "protection_barrier")
        up = _exact_decimal(self.upside_participation, "upside_participation")
        fc = _exact_decimal(self.fixed_coupon_rate, "fixed_coupon_rate")
        if il <= _ZERO or pb < _ZERO or up < _ZERO or fc < _ZERO:
            raise ValueError("Invalid PrincipalAtRiskPayoff parameters")
        object.__setattr__(self, "initial_level", il)
        object.__setattr__(self, "protection_barrier", pb)
        object.__setattr__(self, "upside_participation", up)
        object.__setattr__(self, "fixed_coupon_rate", fc)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.underlying_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:underlying",
                dependency_kind="observable",
                target_reference=self.underlying_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        spot, ok = resolve_structured_value(context, self.underlying_key)
        if not ok or spot is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.underlying_key,),
            )

        safe = (spot >= self.protection_barrier) if self.barrier_inclusive_safe else (spot > self.protection_barrier)
        if safe:
            upside = max((spot / self.initial_level) - _ONE, _ZERO) * self.upside_participation
            redemption_factor = _ONE + upside
        elif self.buffer_style:
            loss_frac = (self.protection_barrier - spot) / self.initial_level
            redemption_factor = max(_ONE - loss_frac, _ZERO)
        else:
            redemption_factor = max(spot / self.initial_level, _ZERO)

        total = self.notional * (redemption_factor + self.fixed_coupon_rate)
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"barrier_breached={not safe}",
                f"redemption_factor={format(redemption_factor.normalize(), 'f')}",
            ),
        )

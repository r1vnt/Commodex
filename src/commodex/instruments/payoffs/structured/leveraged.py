"""Leveraged structured payoff applying contractual exposure multiplier (symmetric or asymmetric) (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff

__all__ = ("LeveragedStructuredPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class LeveragedStructuredPayoff(BaseStructuredPayoff):
    """Applies contractual leverage multiplier (optionally asymmetric upside vs downside) to an underlying payoff."""

    underlying_payoff: PayoffProtocol
    leverage_factor: Decimal = Decimal("1")
    downside_leverage_factor: Decimal | None = None  # Defaults to leverage_factor

    def __post_init__(self) -> None:
        super().__post_init__()
        lf = _exact_decimal(self.leverage_factor, "leverage_factor")
        if lf < _ZERO:
            raise ValueError("leverage_factor must be >= 0")
        object.__setattr__(self, "leverage_factor", lf)
        dlf = (
            _exact_decimal(self.downside_leverage_factor, "downside_leverage_factor")
            if self.downside_leverage_factor is not None
            else lf
        )
        if dlf < _ZERO:
            raise ValueError("downside_leverage_factor must be >= 0")
        object.__setattr__(self, "downside_leverage_factor", dlf)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_payoff.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        inner = self.underlying_payoff.evaluate(context)
        if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner.unresolved_requirements,
                component_results=(inner,),
            )
        assert self.downside_leverage_factor is not None
        mult = self.leverage_factor if inner.value >= _ZERO else self.downside_leverage_factor
        lev = inner.value * mult
        signed = apply_rounding(
            lev * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=(inner,),
            diagnostics=(f"applied_leverage={format(mult.normalize(), 'f')}",),
        )

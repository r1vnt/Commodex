"""Commodity-linked note payoff combining principal redemption, coupon stream, and commodity index leg (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff

__all__ = ("CommodityLinkedNotePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CommodityLinkedNotePayoff(BaseStructuredPayoff):
    """Structured commodity-linked note assembling redemption leg + optional coupon leg + optional commodity leg."""

    redemption_payoff: PayoffProtocol
    coupon_payoff: PayoffProtocol | None = None
    commodity_leg_payoff: PayoffProtocol | None = None

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = list(self.redemption_payoff.get_dependencies())
        if self.coupon_payoff is not None:
            deps.extend(self.coupon_payoff.get_dependencies())
        if self.commodity_leg_payoff is not None:
            deps.extend(self.commodity_leg_payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        legs: list[PayoffProtocol] = [self.redemption_payoff]
        if self.coupon_payoff is not None:
            legs.append(self.coupon_payoff)
        if self.commodity_leg_payoff is not None:
            legs.append(self.commodity_leg_payoff)

        comp: list[PayoffResult] = []
        missing: list[str] = []
        total = _ZERO
        realised = 0
        for leg in legs:
            r = leg.evaluate(context)
            comp.append(r)
            if r.status is EvaluationStatus.COMPLETE and r.value is not None:
                total += r.value
                realised += 1
            else:
                missing.extend(r.unresolved_requirements)

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
                component_results=tuple(comp),
            )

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
            component_results=tuple(comp),
            diagnostics=(f"cln_legs={len(legs)}",),
        )

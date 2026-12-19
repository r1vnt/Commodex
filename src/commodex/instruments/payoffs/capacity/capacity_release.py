"""Secondary capacity-release credit/revenue payoff with optional revenue sharing (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseCapacityPayoff, CapacityRateSpec
from .reservation_fee import compute_reservation_fee

__all__ = ("CapacityReleasePayoff",)


@dataclass(frozen=True, kw_only=True)
class CapacityReleasePayoff(BaseCapacityPayoff):
    """Credit/revenue from releasing reserved capacity on secondary market: ``share * Q_released * R_release * N``."""

    released_capacity_key: str
    release_rate_spec: CapacityRateSpec
    billing_periods: Decimal = Decimal("1")
    holder_revenue_share: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "released_capacity_key", _text(self.released_capacity_key, "released_capacity_key"))
        if not isinstance(self.release_rate_spec, CapacityRateSpec):
            raise TypeError("release_rate_spec must be a CapacityRateSpec")
        bp = _exact_decimal(self.billing_periods, "billing_periods")
        if bp < Decimal("0"):
            raise ValueError("billing_periods must be >= 0")
        object.__setattr__(self, "billing_periods", bp)
        sh = _exact_decimal(self.holder_revenue_share, "holder_revenue_share")
        if sh < Decimal("0") or sh > Decimal("1"):
            raise ValueError("holder_revenue_share must lie in [0, 1]")
        object.__setattr__(self, "holder_revenue_share", sh)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_rel, ok_q = resolve_linear_input(context, self.released_capacity_key)
        if not ok_q or q_rel is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.released_capacity_key,),
            )
        gross, miss = compute_reservation_fee(q_rel, self.release_rate_spec, billing_periods=self.billing_periods, context=context)
        if miss or gross is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )
        signed = apply_rounding(
            gross * self.holder_revenue_share * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q_rel * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"holder_revenue_share={format(self.holder_revenue_share.normalize(), 'f')}",),
        )

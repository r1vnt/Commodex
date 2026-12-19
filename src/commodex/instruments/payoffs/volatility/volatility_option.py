"""Option on realised volatility ``N_vol * max(sqrt(RV) - K_vol, 0)`` or put (Section 17.1 & 17.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding
from ..types import PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from ..variance.base import extract_price_points
from .realised_volatility import compute_realised_volatility
from .volatility_swap import VolatilitySwapPayoff

__all__ = ("VolatilityOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class VolatilityOptionPayoff(VolatilitySwapPayoff):
    """Call or put option on realised volatility ``sqrt(RV)`` under explicit volatility quotation scale."""

    right: PayoffRight = PayoffRight.CALL

    def __post_init__(self) -> None:
        super().__post_init__()
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        if r not in (PayoffRight.CALL, PayoffRight.PUT):
            raise ValueError(f"VolatilityOptionPayoff right must be CALL or PUT (got {r!r})")
        object.__setattr__(self, "right", r)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pts = extract_price_points(context, self.series_key)
        if pts is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
            )

        vol_res = compute_realised_volatility(
            self.series_key, pts, self.methodology, quote_basis=self.quote_basis
        )
        if not vol_res.is_complete or vol_res.quoted_volatility is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if vol_res.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
                diagnostics=vol_res.diagnostics,
            )

        qvol = vol_res.quoted_volatility
        if self.right is PayoffRight.CALL:
            per_unit = call_intrinsic_per_unit(qvol, self.volatility_strike)
        else:
            per_unit = put_intrinsic_per_unit(qvol, self.volatility_strike)

        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * per_unit * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=eff_notional,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"right={self.right.value}",
                f"quote_basis={self.quote_basis.value}",
                f"quoted_vol={format(qvol.normalize(), 'f')}",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )

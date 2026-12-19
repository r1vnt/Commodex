"""Annualised realised variance helper and pure annualised-variance payoff (Section 17.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.volatility.annualisation import AnnualisationBasis, annualisation_factor
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import (
    BaseVariancePayoff,
    convert_variance_to_quote_basis,
    extract_price_points,
)
from .realised_variance import compute_realised_variance

__all__ = (
    "annualise_realised_variance",
    "AnnualisedVariancePayoff",
)


def annualise_realised_variance(
    period_variance: Decimal,
    basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252,
    *,
    eligible_periods: int | None = None,
) -> Decimal:
    """Annualise a single-period variance by multiplying by the exact annualisation factor ``A``."""
    pv = _exact_decimal(period_variance, "period_variance")
    if pv < Decimal("0"):
        raise ValueError(f"period_variance must be >= 0 (got {pv})")
    return pv * annualisation_factor(basis, eligible_periods=eligible_periods)


@dataclass(frozen=True, kw_only=True)
class AnnualisedVariancePayoff(BaseVariancePayoff):
    """Pure annualised realised variance payoff ``Pi = N_var * RV`` (strike = 0)."""

    overnight_flags_key: str | None = None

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
        ov_flags = context.get(self.overnight_flags_key) if (self.overnight_flags_key and isinstance(context, dict)) else None
        rv_res = compute_realised_variance(self.series_key, pts, self.methodology, overnight_flags=ov_flags)
        if not rv_res.is_complete or rv_res.annualised_variance is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if rv_res.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
                diagnostics=rv_res.diagnostics,
            )

        quoted_rv = convert_variance_to_quote_basis(rv_res.annualised_variance, self.quote_basis)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * quoted_rv * self.position_side.sign, self.rounding, unit=self.currency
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
                f"quote_basis={self.quote_basis.value}",
                f"quoted_rv={format(quoted_rv.normalize(), 'f')}",
                *rv_res.diagnostics,
            ),
        )

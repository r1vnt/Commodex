"""Variance swap payoff ``Pi = N_var * (RV - K_var)`` with explicit quotation scale (Section 17.2 & 17.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseVariancePayoff,
    VarianceMethodology,
    VarianceQuotationBasis,
    convert_variance_to_quote_basis,
    extract_price_points,
)
from .realised_variance import RealisedVarianceResult, compute_realised_variance

__all__ = (
    "variance_notional_from_vega",
    "VarianceSwapPayoff",
)


def variance_notional_from_vega(vega_notional: Decimal, volatility_strike: Decimal) -> Decimal:
    """Standard conversion ``N_var = N_vega / (2 * K_vol)`` (matching units of ``vega_notional`` and ``K_vol``)."""
    vn = _exact_decimal(vega_notional, "vega_notional")
    kv = _exact_decimal(volatility_strike, "volatility_strike")
    if vn < Decimal("0"):
        raise ValueError("vega_notional must be >= 0")
    if kv <= Decimal("0"):
        raise ValueError("volatility_strike must be > 0 to convert vega notional to variance notional")
    return vn / (Decimal("2") * kv)


@dataclass(frozen=True, kw_only=True)
class VarianceSwapPayoff(BaseVariancePayoff):
    """Standard variance swap ``Pi = N_var * (RV - K_var)`` on ``VARIANCE_UNIT`` or ``VARIANCE_POINT`` scale."""

    variance_strike: Decimal
    overnight_flags_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        kv = _exact_decimal(self.variance_strike, "variance_strike")
        if kv < Decimal("0"):
            raise ValueError(f"variance_strike must be >= 0 (got {kv})")
        object.__setattr__(self, "variance_strike", kv)

    @classmethod
    def from_vega_notional(
        cls,
        *,
        payoff_id: str,
        series_key: str,
        currency: str,
        vega_notional: Decimal,
        volatility_strike_points: Decimal,
        methodology: VarianceMethodology = VarianceMethodology(),
        **kwargs: Any,
    ) -> VarianceSwapPayoff:
        """Construct a ``VARIANCE_POINT`` variance swap from vega notional and volatility strike in percentage points."""
        kv_pts = _exact_decimal(volatility_strike_points, "volatility_strike_points")
        if kv_pts <= Decimal("0"):
            raise ValueError("volatility_strike_points must be > 0")
        n_var = variance_notional_from_vega(vega_notional, kv_pts)
        return cls(
            payoff_id=payoff_id,
            series_key=series_key,
            currency=currency,
            methodology=methodology,
            quote_basis=VarianceQuotationBasis.VARIANCE_POINT,
            notional=n_var,
            variance_strike=kv_pts * kv_pts,
            **kwargs,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:series",
                dependency_kind="observation_series",
                target_reference=self.series_key,
            ),
        )

    def _compute_rv_result(self, context: Any) -> RealisedVarianceResult | None:
        pts = extract_price_points(context, self.series_key)
        if pts is None:
            return None
        ov_flags = (
            context.get(self.overnight_flags_key)
            if (self.overnight_flags_key and isinstance(context, Mapping))
            else None
        )
        return compute_realised_variance(self.series_key, pts, self.methodology, overnight_flags=ov_flags)

    def _adjust_quoted_rv(self, quoted_rv: Decimal) -> tuple[Decimal, tuple[str, ...]]:
        return quoted_rv, ()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rv_res = self._compute_rv_result(context)
        if rv_res is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
            )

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
        eff_rv, adj_diags = self._adjust_quoted_rv(quoted_rv)
        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * (eff_rv - self.variance_strike) * self.position_side.sign,
            self.rounding,
            unit=self.currency,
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
                f"effective_rv={format(eff_rv.normalize(), 'f')}",
                f"variance_strike={format(self.variance_strike.normalize(), 'f')}",
                *adj_diags,
                *rv_res.diagnostics,
            ),
        )

"""Corridor variance swap accumulating squared returns only while underlying stays in ``[L, U]`` (Section 17.1 & 17.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.volatility.annualisation import annualisation_factor
from ..enums import BoundaryTreatment, EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..range.base import is_in_range
from ..types import PayoffResult
from .base import (
    BaseVariancePayoff,
    compute_returns_from_methodology,
    convert_variance_to_quote_basis,
    extract_price_points,
)

__all__ = (
    "CorridorReferenceSide",
    "CorridorDenominatorMode",
    "CorridorVarianceSwapPayoff",
)


class CorridorReferenceSide(StrEnum):
    """Which price of each return interval ``(S_{i-1}, S_i)`` determines corridor eligibility."""

    START = "start"
    END = "end"
    BOTH = "both"


class CorridorDenominatorMode(StrEnum):
    """Denominator for corridor variance: total observation count (corridor) vs eligible count (conditional)."""

    TOTAL_OBSERVATIONS = "total_observations"
    ELIGIBLE_OBSERVATIONS = "eligible_observations"


@dataclass(frozen=True, kw_only=True)
class CorridorVarianceSwapPayoff(BaseVariancePayoff):
    """Corridor variance swap: ``RV_corr = (A / N) * sum_{i: S_i in [L, U]} r_i^2``."""

    variance_strike: Decimal
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    corridor_reference_side: CorridorReferenceSide = CorridorReferenceSide.START
    denominator_mode: CorridorDenominatorMode = CorridorDenominatorMode.TOTAL_OBSERVATIONS
    variance_cap: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        kv = _exact_decimal(self.variance_strike, "variance_strike")
        if kv < Decimal("0"):
            raise ValueError(f"variance_strike must be >= 0 (got {kv})")
        object.__setattr__(self, "variance_strike", kv)
        lo = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lo is None and hi is None:
            raise ValueError("CorridorVarianceSwapPayoff requires at least one of lower_bound or upper_bound")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"lower_bound ({lo}) cannot exceed upper_bound ({hi})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)
        lb = self.lower_boundary if isinstance(self.lower_boundary, BoundaryTreatment) else BoundaryTreatment(str(self.lower_boundary))
        ub = self.upper_boundary if isinstance(self.upper_boundary, BoundaryTreatment) else BoundaryTreatment(str(self.upper_boundary))
        object.__setattr__(self, "lower_boundary", lb)
        object.__setattr__(self, "upper_boundary", ub)
        crs = (
            self.corridor_reference_side
            if isinstance(self.corridor_reference_side, CorridorReferenceSide)
            else CorridorReferenceSide(str(self.corridor_reference_side))
        )
        dm = (
            self.denominator_mode
            if isinstance(self.denominator_mode, CorridorDenominatorMode)
            else CorridorDenominatorMode(str(self.denominator_mode))
        )
        object.__setattr__(self, "corridor_reference_side", crs)
        object.__setattr__(self, "denominator_mode", dm)
        if self.variance_cap is not None:
            vc = _exact_decimal(self.variance_cap, "variance_cap")
            if vc < Decimal("0"):
                raise ValueError("variance_cap must be >= 0")
            object.__setattr__(self, "variance_cap", vc)

    def _is_return_eligible(self, start_price: Decimal, end_price: Decimal) -> bool:
        def _ok(p: Decimal) -> bool:
            return is_in_range(
                p,
                lower_bound=self.lower_bound,
                upper_bound=self.upper_bound,
                lower_boundary=self.lower_boundary,
                upper_boundary=self.upper_boundary,
            )

        if self.corridor_reference_side is CorridorReferenceSide.START:
            return _ok(start_price)
        if self.corridor_reference_side is CorridorReferenceSide.END:
            return _ok(end_price)
        return _ok(start_price) and _ok(end_price)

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

        sample = compute_returns_from_methodology(self.series_key, pts, self.methodology)
        n_total = len(sample.returns)
        if (self.methodology.expected_sample_count is not None and n_total < self.methodology.expected_sample_count) or (
            n_total < self.methodology.min_sample_count
        ):
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if n_total > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.series_key,),
                diagnostics=(f"sample_count={n_total}",),
            )

        elig_ss = Decimal("0")
        elig_weight = Decimal("0")
        elig_count = 0
        total_weight = sum(sample.weights, Decimal("0"))

        for ret, w in zip(sample.returns, sample.weights):
            assert ret.start_price is not None and ret.end_price is not None
            if self._is_return_eligible(ret.start_price, ret.end_price):
                elig_ss += w * ret.value * ret.value
                elig_weight += w
                elig_count += 1

        ann_factor = annualisation_factor(
            self.methodology.annualisation_basis, eligible_periods=self.methodology.eligible_periods
        )
        if self.denominator_mode is CorridorDenominatorMode.ELIGIBLE_OBSERVATIONS:
            if elig_count == 0 or elig_weight == Decimal("0"):
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=Decimal("0"),
                    currency=self.currency,
                    unit=self.currency,
                    diagnostics=("eligible_observations=0", "conditional_variance_vacuous=True"),
                )
            ann_rv = ann_factor * (elig_ss / elig_weight)
        else:
            ann_rv = ann_factor * (elig_ss / total_weight)

        quoted_rv = convert_variance_to_quote_basis(ann_rv, self.quote_basis)
        if self.variance_cap is not None and quoted_rv > self.variance_cap:
            quoted_rv = self.variance_cap

        eff_notional = self.notional * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * (quoted_rv - self.variance_strike) * self.position_side.sign,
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
                f"denominator_mode={self.denominator_mode.value}",
                f"eligible_observations={elig_count}/{n_total}",
                f"quoted_rv={format(quoted_rv.normalize(), 'f')}",
            ),
        )

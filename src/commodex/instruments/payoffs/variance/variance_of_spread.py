"""Variance of a commodity spread ``S_t = a * P_{1,t} - b * P_{2,t}`` using Observables alignment (Section 17.1 & 17.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from ...observables.alignment import (
    AlignableObservation,
    AlignmentMethod,
    AlignmentStatus,
    align_by_reference_date,
)
from ...observables.returns import PricePoint, ReturnType
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseVariancePayoff,
    VarianceMethodology,
    convert_variance_to_quote_basis,
    extract_price_points,
)
from .realised_variance import compute_realised_variance

__all__ = ("VarianceOfSpreadPayoff",)

_UTC = timezone.utc


@dataclass(frozen=True, kw_only=True)
class VarianceOfSpreadPayoff(BaseVariancePayoff):
    """Realised variance swap on an aligned commodity spread ``S_t = a * P_{1,t} - b * P_{2,t}``.

    Defaults to ``ReturnType.PRICE_DIFFERENCE`` because commodity spreads regularly cross zero
    and take negative values where percentage/logarithmic returns are undefined.
    """

    series_key: str = "spread"
    leg_1_key: str
    leg_2_key: str
    leg_1_coeff: Decimal = Decimal("1")
    leg_2_coeff: Decimal = Decimal("1")
    variance_strike: Decimal
    alignment_method: AlignmentMethod = AlignmentMethod.CALENDAR
    methodology: VarianceMethodology = field(
        default_factory=lambda: VarianceMethodology(return_type=ReturnType.PRICE_DIFFERENCE)
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_1_key", _text(self.leg_1_key, "leg_1_key"))
        object.__setattr__(self, "leg_2_key", _text(self.leg_2_key, "leg_2_key"))
        object.__setattr__(self, "leg_1_coeff", _exact_decimal(self.leg_1_coeff, "leg_1_coeff"))
        object.__setattr__(self, "leg_2_coeff", _exact_decimal(self.leg_2_coeff, "leg_2_coeff"))
        kv = _exact_decimal(self.variance_strike, "variance_strike")
        if kv < Decimal("0"):
            raise ValueError(f"variance_strike must be >= 0 (got {kv})")
        object.__setattr__(self, "variance_strike", kv)
        am = (
            self.alignment_method
            if isinstance(self.alignment_method, AlignmentMethod)
            else AlignmentMethod(str(self.alignment_method))
        )
        object.__setattr__(self, "alignment_method", am)
        super().__post_init__()

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.leg_1_key, self.leg_2_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg_1",
                dependency_kind="observation_series",
                target_reference=self.leg_1_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:leg_2",
                dependency_kind="observation_series",
                target_reference=self.leg_2_key,
            ),
        )

    def _align_spread_series(
        self, pts1: tuple[PricePoint, ...], pts2: tuple[PricePoint, ...]
    ) -> tuple[PricePoint, ...]:
        obs2 = tuple(
            AlignableObservation(
                observation_id=f"{self.leg_2_key}:{i}",
                observable_reference=self.leg_2_key,
                value=p.value,
                unit=p.unit or "1",
                currency=p.currency,
                observed_at=datetime(p.reference_date.year, p.reference_date.month, p.reference_date.day, tzinfo=_UTC),
                reference_date=p.reference_date,
            )
            for i, p in enumerate(pts2)
        )
        target_dates = [p.reference_date for p in pts1]
        aligned = align_by_reference_date(target_dates, obs2)
        spread_pts: list[PricePoint] = []
        for p1, match in zip(pts1, aligned.matches):
            if match.status is AlignmentStatus.MATCHED and match.matched_observation is not None:
                s_val = self.leg_1_coeff * p1.value - self.leg_2_coeff * match.matched_observation.value
                spread_pts.append(
                    PricePoint(
                        reference_date=p1.reference_date,
                        value=s_val,
                        currency=self.currency,
                        unit=p1.unit,
                    )
                )
        return tuple(spread_pts)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pts1 = extract_price_points(context, self.leg_1_key)
        pts2 = extract_price_points(context, self.leg_2_key)
        missing: list[str] = []
        if pts1 is None:
            missing.append(self.leg_1_key)
        if pts2 is None:
            missing.append(self.leg_2_key)
        if missing or pts1 is None or pts2 is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (pts1 is not None or pts2 is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        spread_pts = self._align_spread_series(pts1, pts2)
        rv_res = compute_realised_variance(f"{self.leg_1_key}-{self.leg_2_key}", spread_pts, self.methodology)
        if not rv_res.is_complete or rv_res.annualised_variance is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if rv_res.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.leg_1_key, self.leg_2_key),
                diagnostics=(f"aligned_spread_points={len(spread_pts)}", *rv_res.diagnostics),
            )

        quoted_rv = convert_variance_to_quote_basis(rv_res.annualised_variance, self.quote_basis)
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
                f"aligned_spread_points={len(spread_pts)}",
                f"quoted_rv={format(quoted_rv.normalize(), 'f')}",
                *rv_res.diagnostics,
            ),
        )

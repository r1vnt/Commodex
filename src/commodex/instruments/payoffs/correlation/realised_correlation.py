"""Realised correlation engine with Observables alignment, bounds, and zero-variance policy (Section 17.4 & 17.5)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum

from ...observables.alignment import (
    AlignableObservation,
    AlignmentMethod,
    AlignmentStatus,
    align_by_reference_date,
)
from ...observables.enums import ObservationFrequency
from ...observables.returns import NegativePriceReturnPolicy, PricePoint, ReturnType
from ...observables.volatility.annualisation import AnnualisationBasis, annualisation_factor
from ..primitives.types import _exact_decimal
from ..variance.base import (
    EstimatorKind,
    VarianceMethodology,
    compute_returns_from_methodology,
)

__all__ = (
    "ZeroVariancePolicy",
    "CorrelationQuotationBasis",
    "CorrelationMethodology",
    "RealisedCorrelationResult",
    "align_paired_price_series",
    "convert_correlation_to_quote_basis",
    "compute_realised_correlation",
)

_UTC = timezone.utc
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
_ROUNDING_TOL = Decimal("1e-24")


class ZeroVariancePolicy(StrEnum):
    """Explicit handling when realised variance of either leg is zero (correlation is mathematically undefined)."""

    ERROR = "error"
    INVALID = "invalid"
    UNRESOLVED = "unresolved"


class CorrelationQuotationBasis(StrEnum):
    """Explicit decimal ``[-1, 1]`` vs percentage-point ``[-100, 100]`` correlation scale."""

    DECIMAL = "decimal"
    PERCENTAGE_POINTS = "percentage_points"


@dataclass(frozen=True, slots=True, kw_only=True)
class CorrelationMethodology:
    """Explicit contractual methodology required for realised correlation and covariance (Section 17.4 & 17.5)."""

    return_type: ReturnType = ReturnType.LOGARITHMIC
    estimator_kind: EstimatorKind = EstimatorKind.SAMPLE_MEAN_ADJUSTED
    alignment_method: AlignmentMethod = AlignmentMethod.CALENDAR
    observation_frequency: ObservationFrequency = ObservationFrequency.DAILY
    annualisation_basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252
    negative_price_policy: NegativePriceReturnPolicy = NegativePriceReturnPolicy.REQUIRE_POSITIVE_DENOMINATOR
    explicit_shift: Decimal | None = None
    normalisation_scale: Decimal | None = None
    zero_variance_policy: ZeroVariancePolicy = ZeroVariancePolicy.ERROR
    min_paired_observations: int = 2
    expected_paired_observations: int | None = None
    excluded_dates: frozenset[date] = frozenset()
    eligible_periods: int | None = None

    def __post_init__(self) -> None:
        rt = self.return_type if isinstance(self.return_type, ReturnType) else ReturnType(str(self.return_type))
        ek = self.estimator_kind if isinstance(self.estimator_kind, EstimatorKind) else EstimatorKind(str(self.estimator_kind))
        am = self.alignment_method if isinstance(self.alignment_method, AlignmentMethod) else AlignmentMethod(str(self.alignment_method))
        of = (
            self.observation_frequency
            if isinstance(self.observation_frequency, ObservationFrequency)
            else ObservationFrequency(str(self.observation_frequency))
        )
        np = (
            self.negative_price_policy
            if isinstance(self.negative_price_policy, NegativePriceReturnPolicy)
            else NegativePriceReturnPolicy(str(self.negative_price_policy))
        )
        zvp = (
            self.zero_variance_policy
            if isinstance(self.zero_variance_policy, ZeroVariancePolicy)
            else ZeroVariancePolicy(str(self.zero_variance_policy))
        )
        annualisation_factor(self.annualisation_basis, eligible_periods=self.eligible_periods)

        object.__setattr__(self, "return_type", rt)
        object.__setattr__(self, "estimator_kind", ek)
        object.__setattr__(self, "alignment_method", am)
        object.__setattr__(self, "observation_frequency", of)
        object.__setattr__(self, "negative_price_policy", np)
        object.__setattr__(self, "zero_variance_policy", zvp)

        if self.explicit_shift is not None:
            object.__setattr__(self, "explicit_shift", _exact_decimal(self.explicit_shift, "explicit_shift"))
        if self.normalisation_scale is not None:
            ns = _exact_decimal(self.normalisation_scale, "normalisation_scale")
            if ns <= Decimal("0"):
                raise ValueError("normalisation_scale must be > 0")
            object.__setattr__(self, "normalisation_scale", ns)
        if (
            isinstance(self.min_paired_observations, bool)
            or not isinstance(self.min_paired_observations, int)
            or self.min_paired_observations < 1
        ):
            raise ValueError("min_paired_observations must be >= 1")
        if ek is EstimatorKind.SAMPLE_MEAN_ADJUSTED and self.min_paired_observations < 2:
            object.__setattr__(self, "min_paired_observations", 2)
        if self.expected_paired_observations is not None:
            if (
                isinstance(self.expected_paired_observations, bool)
                or not isinstance(self.expected_paired_observations, int)
                or self.expected_paired_observations < 1
            ):
                raise ValueError("expected_paired_observations must be >= 1")
        object.__setattr__(self, "excluded_dates", frozenset(self.excluded_dates))

    def to_variance_methodology(self) -> VarianceMethodology:
        return VarianceMethodology(
            return_type=self.return_type,
            annualisation_basis=self.annualisation_basis,
            estimator_kind=self.estimator_kind,
            negative_price_policy=self.negative_price_policy,
            explicit_shift=self.explicit_shift,
            normalisation_scale=self.normalisation_scale,
            min_sample_count=self.min_paired_observations,
            expected_sample_count=self.expected_paired_observations,
            excluded_dates=self.excluded_dates,
            eligible_periods=self.eligible_periods,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedCorrelationResult:
    """Immutable realised correlation result with zero-variance and completeness tracking."""

    is_complete: bool
    is_partial: bool
    is_invalid: bool = False
    correlation: Decimal | None = None  # Decimal scale in [-1, 1]
    paired_sample_count: int = 0
    unmatched_count: int = 0
    diagnostics: tuple[str, ...] = ()


def convert_correlation_to_quote_basis(
    decimal_correlation: Decimal,
    basis: CorrelationQuotationBasis,
) -> Decimal:
    """Convert decimal correlation ``rho in [-1, 1]`` into ``DECIMAL`` or ``PERCENTAGE_POINTS`` (x 100)."""
    rho = _exact_decimal(decimal_correlation, "decimal_correlation")
    if basis is CorrelationQuotationBasis.DECIMAL:
        return rho
    return rho * _HUNDRED


def align_paired_price_series(
    id_1: str,
    series_1: Sequence[PricePoint],
    id_2: str,
    series_2: Sequence[PricePoint],
    *,
    alignment_method: AlignmentMethod = AlignmentMethod.CALENDAR,
) -> tuple[tuple[PricePoint, ...], tuple[PricePoint, ...], int]:
    """Align two price series on shared reference dates using ``observables.alignment``."""
    pts1 = tuple(series_1)
    pts2 = tuple(series_2)
    obs2 = tuple(
        AlignableObservation(
            observation_id=f"{id_2}:{i}",
            observable_reference=id_2,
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
    out1: list[PricePoint] = []
    out2: list[PricePoint] = []
    unmatched = 0
    for p1, match in zip(pts1, aligned.matches):
        if match.status is AlignmentStatus.MATCHED and match.matched_observation is not None:
            out1.append(p1)
            out2.append(
                PricePoint(
                    reference_date=p1.reference_date,
                    value=match.matched_observation.value,
                    currency=match.matched_observation.currency,
                    unit=match.matched_observation.unit,
                )
            )
        else:
            unmatched += 1
    return tuple(out1), tuple(out2), unmatched


def compute_realised_correlation(
    id_1: str,
    series_1: Sequence[PricePoint],
    id_2: str,
    series_2: Sequence[PricePoint],
    methodology: CorrelationMethodology | None = None,
) -> RealisedCorrelationResult:
    """Compute realised pairwise correlation strictly enforcing paired alignment, bounds, and zero-variance policy."""
    meth = methodology if methodology is not None else CorrelationMethodology()
    a1, a2, unmatched = align_paired_price_series(
        id_1, series_1, id_2, series_2, alignment_method=meth.alignment_method
    )
    vm = meth.to_variance_methodology()
    s1 = compute_returns_from_methodology(id_1, a1, vm)
    s2 = compute_returns_from_methodology(id_2, a2, vm)
    n = min(len(s1.returns), len(s2.returns))

    if meth.expected_paired_observations is not None and n < meth.expected_paired_observations:
        return RealisedCorrelationResult(
            is_complete=False,
            is_partial=(n > 0),
            paired_sample_count=n,
            unmatched_count=unmatched,
            diagnostics=(
                f"paired_sample_count={n}",
                f"expected_paired_observations={meth.expected_paired_observations}",
            ),
        )
    if n < meth.min_paired_observations:
        return RealisedCorrelationResult(
            is_complete=False,
            is_partial=(n > 0),
            paired_sample_count=n,
            unmatched_count=unmatched,
            diagnostics=(
                f"paired_sample_count={n}",
                f"min_paired_observations={meth.min_paired_observations}",
            ),
        )

    r1 = [r.value for r in s1.returns[:n]]
    r2 = [r.value for r in s2.returns[:n]]

    if meth.estimator_kind is EstimatorKind.ZERO_MEAN:
        d1 = r1
        d2 = r2
    else:
        m1 = sum(r1, Decimal("0")) / Decimal(n)
        m2 = sum(r2, Decimal("0")) / Decimal(n)
        d1 = [x - m1 for x in r1]
        d2 = [y - m2 for y in r2]

    sxx = sum((x * x for x in d1), Decimal("0"))
    syy = sum((y * y for y in d2), Decimal("0"))
    sxy = sum((x * y for x, y in zip(d1, d2)), Decimal("0"))

    if sxx == Decimal("0") or syy == Decimal("0"):
        if meth.zero_variance_policy is ZeroVariancePolicy.ERROR:
            raise ValueError(
                f"Realised correlation between {id_1!r} and {id_2!r} is undefined when variance is zero "
                f"(sxx={sxx}, syy={syy})"
            )
        if meth.zero_variance_policy is ZeroVariancePolicy.UNRESOLVED:
            return RealisedCorrelationResult(
                is_complete=False,
                is_partial=False,
                is_invalid=False,
                correlation=None,
                paired_sample_count=n,
                unmatched_count=unmatched,
                diagnostics=("zero_variance=undefined_correlation",),
            )
        return RealisedCorrelationResult(
            is_complete=False,
            is_partial=False,
            is_invalid=True,
            correlation=None,
            paired_sample_count=n,
            unmatched_count=unmatched,
            diagnostics=("zero_variance=undefined_correlation",),
        )

    denom = (sxx * syy).sqrt()
    rho = sxy / denom

    # Guard strict mathematical bounds [-1, 1] allowing only 28-digit Decimal rounding drift
    if rho > _ONE:
        if rho - _ONE <= _ROUNDING_TOL:
            rho = _ONE
        else:
            raise ValueError(f"Computed correlation {rho} exceeded +1")
    elif rho < -_ONE:
        if -_ONE - rho <= _ROUNDING_TOL:
            rho = -_ONE
        else:
            raise ValueError(f"Computed correlation {rho} fell below -1")

    return RealisedCorrelationResult(
        is_complete=True,
        is_partial=False,
        correlation=rho,
        paired_sample_count=n,
        unmatched_count=unmatched,
        diagnostics=(
            f"estimator={meth.estimator_kind.value}",
            f"return_type={meth.return_type.value}",
            f"alignment={meth.alignment_method.value}",
            f"frequency={meth.observation_frequency.value}",
            f"paired_sample_count={n}",
        ),
    )

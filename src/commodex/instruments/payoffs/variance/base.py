"""Shared methodology, quotation-scale, return extraction, and base models for variance payoffs (Section 17)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...observables.returns import (
    MissingPeriodPolicy,
    NegativePriceReturnPolicy,
    PricePoint,
    ReturnObservation,
    ReturnType,
    compute_log_return,
    compute_normalised_return,
    compute_price_difference,
    compute_simple_return,
)
from ...observables.volatility.annualisation import AnnualisationBasis, annualisation_factor
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "VarianceQuotationBasis",
    "EstimatorKind",
    "OvernightReturnTreatment",
    "VarianceMethodology",
    "ComputedReturnSample",
    "extract_price_points",
    "compute_returns_from_methodology",
    "convert_variance_to_quote_basis",
    "convert_volatility_to_quote_basis",
    "BaseVariancePayoff",
)

_HUNDRED = Decimal("100")
_TEN_THOUSAND = Decimal("10000")


class VarianceQuotationBasis(StrEnum):
    """Explicit multiplier and strike quotation unit distinguishing decimal vs percentage scales (Section 17.3 & 17.5)."""

    VARIANCE_UNIT = "variance_unit"  # Decimal variance (e.g. 0.04 for 20% vol)
    VARIANCE_POINT = "variance_point"  # Squared percentage points (e.g. 400 for 20% vol)
    VOLATILITY_UNIT = "volatility_unit"  # Decimal volatility (e.g. 0.20 for 20% vol)
    VOLATILITY_POINT = "volatility_point"  # Percentage volatility points (e.g. 20.0 for 20% vol)

    @property
    def is_variance(self) -> bool:
        return self in (VarianceQuotationBasis.VARIANCE_UNIT, VarianceQuotationBasis.VARIANCE_POINT)

    @property
    def is_volatility(self) -> bool:
        return self in (VarianceQuotationBasis.VOLATILITY_UNIT, VarianceQuotationBasis.VOLATILITY_POINT)


class EstimatorKind(StrEnum):
    """Variance / covariance denominator and mean-adjustment convention (Section 17.5)."""

    ZERO_MEAN = "zero_mean"  # (A / n) * sum(r_i^2) — standard variance swap convention
    SAMPLE_MEAN_ADJUSTED = "sample_mean_adjusted"  # (A / (n - 1)) * sum((r_i - r_bar)^2)
    POPULATION_MEAN_ADJUSTED = "population_mean_adjusted"  # (A / n) * sum((r_i - r_bar)^2)


class OvernightReturnTreatment(StrEnum):
    """How session-gap / overnight returns are treated in realised variance (Section 17.5)."""

    INCLUDE = "include"
    EXCLUDE = "exclude"
    SEPARATE_WEIGHT = "separate_weight"


@dataclass(frozen=True, slots=True, kw_only=True)
class VarianceMethodology:
    """Complete contractual methodology for realised variance / volatility computation (Section 17.5)."""

    return_type: ReturnType = ReturnType.LOGARITHMIC
    annualisation_basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252
    estimator_kind: EstimatorKind = EstimatorKind.ZERO_MEAN
    negative_price_policy: NegativePriceReturnPolicy = NegativePriceReturnPolicy.REQUIRE_POSITIVE_DENOMINATOR
    explicit_shift: Decimal | None = None
    normalisation_scale: Decimal | None = None
    missing_return_policy: MissingPeriodPolicy = MissingPeriodPolicy.RAISE
    overnight_treatment: OvernightReturnTreatment = OvernightReturnTreatment.INCLUDE
    overnight_weight: Decimal = Decimal("1")
    min_sample_count: int = 1
    expected_sample_count: int | None = None
    excluded_dates: frozenset[date] = frozenset()
    excluded_indices: frozenset[int] = frozenset()
    eligible_periods: int | None = None

    def __post_init__(self) -> None:
        rt = self.return_type if isinstance(self.return_type, ReturnType) else ReturnType(str(self.return_type))
        object.__setattr__(self, "return_type", rt)
        # Validate annualisation factor eagerly via Observables/Core annualisation
        annualisation_factor(self.annualisation_basis, eligible_periods=self.eligible_periods)
        ek = self.estimator_kind if isinstance(self.estimator_kind, EstimatorKind) else EstimatorKind(str(self.estimator_kind))
        object.__setattr__(self, "estimator_kind", ek)
        np = (
            self.negative_price_policy
            if isinstance(self.negative_price_policy, NegativePriceReturnPolicy)
            else NegativePriceReturnPolicy(str(self.negative_price_policy))
        )
        object.__setattr__(self, "negative_price_policy", np)
        if self.explicit_shift is not None:
            object.__setattr__(self, "explicit_shift", _exact_decimal(self.explicit_shift, "explicit_shift"))
        if self.normalisation_scale is not None:
            ns = _exact_decimal(self.normalisation_scale, "normalisation_scale")
            if ns <= Decimal("0"):
                raise ValueError(f"normalisation_scale must be > 0 (got {ns})")
            object.__setattr__(self, "normalisation_scale", ns)
        mp = (
            self.missing_return_policy
            if isinstance(self.missing_return_policy, MissingPeriodPolicy)
            else MissingPeriodPolicy(str(self.missing_return_policy))
        )
        object.__setattr__(self, "missing_return_policy", mp)
        ot = (
            self.overnight_treatment
            if isinstance(self.overnight_treatment, OvernightReturnTreatment)
            else OvernightReturnTreatment(str(self.overnight_treatment))
        )
        object.__setattr__(self, "overnight_treatment", ot)
        ow = _exact_decimal(self.overnight_weight, "overnight_weight")
        if ow < Decimal("0"):
            raise ValueError(f"overnight_weight must be >= 0 (got {ow})")
        object.__setattr__(self, "overnight_weight", ow)
        if isinstance(self.min_sample_count, bool) or not isinstance(self.min_sample_count, int) or self.min_sample_count < 1:
            raise ValueError("min_sample_count must be an integer >= 1")
        if ek is EstimatorKind.SAMPLE_MEAN_ADJUSTED and self.min_sample_count < 2:
            object.__setattr__(self, "min_sample_count", 2)
        if self.expected_sample_count is not None:
            if (
                isinstance(self.expected_sample_count, bool)
                or not isinstance(self.expected_sample_count, int)
                or self.expected_sample_count < 1
            ):
                raise ValueError("expected_sample_count must be a positive integer")
        object.__setattr__(self, "excluded_dates", frozenset(self.excluded_dates))
        object.__setattr__(self, "excluded_indices", frozenset(self.excluded_indices))


@dataclass(frozen=True, slots=True, kw_only=True)
class ComputedReturnSample:
    """Return series extracted under a :class:`VarianceMethodology` with exclusion and missing-data diagnostics."""

    returns: tuple[ReturnObservation, ...]
    weights: tuple[Decimal, ...]
    excluded_count: int = 0
    missing_count: int = 0
    overnight_count: int = 0


def convert_variance_to_quote_basis(decimal_variance: Decimal, basis: VarianceQuotationBasis) -> Decimal:
    """Convert raw decimal variance ``RV`` into ``VARIANCE_UNIT`` or ``VARIANCE_POINT`` (x 10,000)."""
    rv = _exact_decimal(decimal_variance, "decimal_variance")
    if basis is VarianceQuotationBasis.VARIANCE_UNIT:
        return rv
    if basis is VarianceQuotationBasis.VARIANCE_POINT:
        return rv * _TEN_THOUSAND
    raise ValueError(f"Expected VARIANCE_UNIT or VARIANCE_POINT for variance conversion (got {basis.value!r})")


def convert_volatility_to_quote_basis(decimal_volatility: Decimal, basis: VarianceQuotationBasis) -> Decimal:
    """Convert raw decimal volatility ``sigma`` into ``VOLATILITY_UNIT`` or ``VOLATILITY_POINT`` (x 100)."""
    sig = _exact_decimal(decimal_volatility, "decimal_volatility")
    if basis is VarianceQuotationBasis.VOLATILITY_UNIT:
        return sig
    if basis is VarianceQuotationBasis.VOLATILITY_POINT:
        return sig * _HUNDRED
    raise ValueError(f"Expected VOLATILITY_UNIT or VOLATILITY_POINT for volatility conversion (got {basis.value!r})")


def extract_price_points(context: Any, key: str) -> tuple[PricePoint, ...] | None:
    """Extract ordered :class:`PricePoint` series from ``context`` (mapping, PayoffContext, or ObservationPath)."""
    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(key)
    elif context is not None:
        snap = getattr(context, "observation_snapshot", None)
        if snap is not None and hasattr(snap, "get_series"):
            raw = snap.get_series(key)
        if raw is None:
            params = getattr(context, "contractual_parameters", None)
            if params is not None:
                raw = params.get(key)
        if raw is None:
            state = getattr(context, "contractual_state", None)
            if state is not None and key in state.values:
                raw = state.values[key]

    if raw is None:
        return None

    if hasattr(raw, "points"):
        raw = list(raw.points)
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise TypeError(f"Series {key!r} must be a sequence of PricePoint, (date, Decimal), or Decimal")

    base_day = date(2000, 1, 1)
    out: list[PricePoint] = []
    for idx, item in enumerate(raw):
        if isinstance(item, PricePoint):
            out.append(item)
        elif isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], date):
            out.append(PricePoint(reference_date=item[0], value=_exact_decimal(item[1], f"{key}[{idx}]")))
        elif hasattr(item, "reference_date") and hasattr(item, "value"):
            if item.value is None:
                continue
            out.append(PricePoint(reference_date=item.reference_date, value=_exact_decimal(item.value, f"{key}[{idx}]")))
        elif item is None:
            out.append(PricePoint(reference_date=base_day + timedelta(days=idx), value=Decimal("0")))
        else:
            out.append(
                PricePoint(
                    reference_date=base_day + timedelta(days=idx),
                    value=_exact_decimal(item, f"{key}[{idx}]"),
                )
            )
    return tuple(out)


def _compute_single_return(
    observable_id: str,
    p0: PricePoint,
    p1: PricePoint,
    methodology: VarianceMethodology,
) -> ReturnObservation:
    rt = methodology.return_type
    if rt is ReturnType.LOGARITHMIC:
        return compute_log_return(
            observable_id,
            start_date=p0.reference_date,
            end_date=p1.reference_date,
            start_price=p0.value,
            end_price=p1.value,
            explicit_shift=methodology.explicit_shift,
            currency=p1.currency,
            unit=p1.unit,
        )
    if rt is ReturnType.SIMPLE:
        return compute_simple_return(
            observable_id,
            start_date=p0.reference_date,
            end_date=p1.reference_date,
            start_price=p0.value,
            end_price=p1.value,
            policy=methodology.negative_price_policy,
            explicit_shift=methodology.explicit_shift,
            currency=p1.currency,
            unit=p1.unit,
        )
    if rt is ReturnType.PRICE_DIFFERENCE:
        return compute_price_difference(
            observable_id,
            start_date=p0.reference_date,
            end_date=p1.reference_date,
            start_price=p0.value,
            end_price=p1.value,
            currency=p1.currency,
            unit=p1.unit,
        )
    if rt is ReturnType.NORMALISED:
        if methodology.normalisation_scale is None:
            raise ValueError("ReturnType.NORMALISED requires methodology.normalisation_scale")
        return compute_normalised_return(
            observable_id,
            start_date=p0.reference_date,
            end_date=p1.reference_date,
            start_price=p0.value,
            end_price=p1.value,
            reference_scale=methodology.normalisation_scale,
            currency=p1.currency,
            unit=p1.unit,
        )
    raise ValueError(f"Unsupported return_type for variance/correlation methodology: {rt.value!r}")


def compute_returns_from_methodology(
    observable_id: str,
    points: Sequence[PricePoint],
    methodology: VarianceMethodology,
    *,
    overnight_flags: Sequence[bool] | None = None,
) -> ComputedReturnSample:
    """Compute contractual return observations using Observables return primitives with exclusions & overnight rules."""
    pts = list(points)
    if len(pts) < 2:
        return ComputedReturnSample(returns=(), weights=())

    if overnight_flags is not None and len(overnight_flags) != len(pts) - 1:
        raise ValueError(
            f"overnight_flags length ({len(overnight_flags)}) must equal number of return intervals ({len(pts) - 1})"
        )

    returns: list[ReturnObservation] = []
    weights: list[Decimal] = []
    excluded_count = 0
    overnight_count = 0

    for idx in range(len(pts) - 1):
        p0, p1 = pts[idx], pts[idx + 1]
        if idx in methodology.excluded_indices or p1.reference_date in methodology.excluded_dates:
            excluded_count += 1
            continue

        is_overnight = overnight_flags[idx] if overnight_flags is not None else False
        if is_overnight:
            overnight_count += 1
            if methodology.overnight_treatment is OvernightReturnTreatment.EXCLUDE:
                excluded_count += 1
                continue
            w = (
                methodology.overnight_weight
                if methodology.overnight_treatment is OvernightReturnTreatment.SEPARATE_WEIGHT
                else Decimal("1")
            )
        else:
            w = Decimal("1")

        ret = _compute_single_return(observable_id, p0, p1, methodology)
        returns.append(ret)
        weights.append(w)

    return ComputedReturnSample(
        returns=tuple(returns),
        weights=tuple(weights),
        excluded_count=excluded_count,
        overnight_count=overnight_count,
    )


@dataclass(frozen=True, kw_only=True)
class BaseVariancePayoff(NonLinearPayoff):
    """Common immutable base for variance swap and variance-derived commodity payoffs (Section 17)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    series_key: str
    currency: str
    methodology: VarianceMethodology = VarianceMethodology()
    quote_basis: VarianceQuotationBasis = VarianceQuotationBasis.VARIANCE_UNIT
    notional: Decimal = Decimal("1")
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if not isinstance(self.methodology, VarianceMethodology):
            raise TypeError("methodology must be a VarianceMethodology")
        qb = (
            self.quote_basis
            if isinstance(self.quote_basis, VarianceQuotationBasis)
            else VarianceQuotationBasis(str(self.quote_basis))
        )
        if not qb.is_variance:
            raise ValueError(
                f"Variance payoff requires quote_basis in (VARIANCE_UNIT, VARIANCE_POINT), got {qb.value!r}"
            )
        object.__setattr__(self, "quote_basis", qb)
        n = _exact_decimal(self.notional, "notional")
        if n < Decimal("0"):
            raise ValueError(f"notional must be >= 0 (got {n})")
        object.__setattr__(self, "notional", n)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.series_key,)

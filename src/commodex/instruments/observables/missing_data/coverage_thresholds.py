"""Minimum observation coverage and maximum imputation thresholds (Section 39)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .types import ResolvedDataPoint, ValueResolutionCategory, _exact_decimal_opt

__all__ = (
    "CoverageThresholdPolicy",
    "CoverageThresholdResult",
    "evaluate_coverage_thresholds",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class CoverageThresholdPolicy:
    """Thresholds ensuring imputation or fallbacks cannot silently mask sparse raw observations."""

    min_observed_ratio: Decimal = Decimal("0.8")
    max_unresolved_ratio: Decimal = Decimal("0")
    max_imputed_ratio: Decimal | None = Decimal("0.2")
    max_consecutive_non_observed: int | None = None

    def __post_init__(self) -> None:
        min_obs = _exact_decimal_opt(self.min_observed_ratio, "min_observed_ratio")
        max_unres = _exact_decimal_opt(self.max_unresolved_ratio, "max_unresolved_ratio")
        max_imp = _exact_decimal_opt(self.max_imputed_ratio, "max_imputed_ratio")
        assert min_obs is not None and max_unres is not None
        if not (_ZERO <= min_obs <= _ONE):
            raise ValueError("min_observed_ratio must be in [0, 1]")
        if not (_ZERO <= max_unres <= _ONE):
            raise ValueError("max_unresolved_ratio must be in [0, 1]")
        if max_imp is not None and not (_ZERO <= max_imp <= _ONE):
            raise ValueError("max_imputed_ratio must be in [0, 1]")
        object.__setattr__(self, "min_observed_ratio", min_obs)
        object.__setattr__(self, "max_unresolved_ratio", max_unres)
        object.__setattr__(self, "max_imputed_ratio", max_imp)


@dataclass(frozen=True, slots=True, kw_only=True)
class CoverageThresholdResult:
    """Outcome of evaluating resolved points against a :class:`CoverageThresholdPolicy`."""

    passes: bool
    observed_ratio: Decimal
    unresolved_ratio: Decimal
    imputed_ratio: Decimal
    max_consecutive_non_observed: int
    breaches: tuple[str, ...]


def evaluate_coverage_thresholds(
    points: Sequence[ResolvedDataPoint],
    *,
    policy: CoverageThresholdPolicy,
) -> CoverageThresholdResult:
    """Evaluate whether ``points`` satisfy raw-observation and imputation thresholds."""
    if not isinstance(policy, CoverageThresholdPolicy):
        raise TypeError("policy must be a CoverageThresholdPolicy")
    seq = tuple(points)
    total = len(seq)
    if total == 0:
        return CoverageThresholdResult(
            passes=False,
            observed_ratio=_ZERO,
            unresolved_ratio=_ONE,
            imputed_ratio=_ZERO,
            max_consecutive_non_observed=0,
            breaches=("No data points to evaluate",),
        )

    obs_cnt = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.OBSERVED_ORIGINAL)
    unres_cnt = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.UNRESOLVED_MISSING)
    imp_cnt = sum(1 for p in seq if p.is_imputed)

    max_consec = 0
    curr = 0
    for p in seq:
        if p.resolution_category is ValueResolutionCategory.OBSERVED_ORIGINAL:
            curr = 0
        else:
            curr += 1
            if curr > max_consec:
                max_consec = curr

    obs_ratio = Decimal(obs_cnt) / Decimal(total)
    unres_ratio = Decimal(unres_cnt) / Decimal(total)
    imp_ratio = Decimal(imp_cnt) / Decimal(total)

    breaches: list[str] = []
    if obs_ratio < policy.min_observed_ratio:
        breaches.append(f"observed_ratio ({obs_ratio}) < min_observed_ratio ({policy.min_observed_ratio})")
    if unres_ratio > policy.max_unresolved_ratio:
        breaches.append(f"unresolved_ratio ({unres_ratio}) > max_unresolved_ratio ({policy.max_unresolved_ratio})")
    if policy.max_imputed_ratio is not None and imp_ratio > policy.max_imputed_ratio:
        breaches.append(f"imputed_ratio ({imp_ratio}) > max_imputed_ratio ({policy.max_imputed_ratio})")
    if policy.max_consecutive_non_observed is not None and max_consec > policy.max_consecutive_non_observed:
        breaches.append(
            f"max_consecutive_non_observed ({max_consec}) > limit ({policy.max_consecutive_non_observed})"
        )

    return CoverageThresholdResult(
        passes=not breaches,
        observed_ratio=obs_ratio,
        unresolved_ratio=unres_ratio,
        imputed_ratio=imp_ratio,
        max_consecutive_non_observed=max_consec,
        breaches=tuple(breaches),
    )

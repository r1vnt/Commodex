"""Epistemological diagnostics breaking down resolved missing-data series by category (Section 39.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .types import ResolvedDataPoint, ValueResolutionCategory

__all__ = (
    "MissingDataDiagnostics",
    "build_missing_data_diagnostics",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class MissingDataDiagnostics:
    """Breakdown keeping all Section 39.2 epistemological categories strictly distinct."""

    total_count: int
    observed_original_count: int
    contractual_fallback_count: int
    analytical_imputation_count: int
    model_projection_count: int
    synthetic_scenario_count: int
    unresolved_missing_count: int
    lookahead_biased_count: int
    pending_count: int
    skipped_count: int
    awaiting_manual_decision_count: int
    observed_ratio: Decimal
    imputed_ratio: Decimal


def build_missing_data_diagnostics(
    points: Sequence[ResolvedDataPoint],
) -> MissingDataDiagnostics:
    """Build a :class:`MissingDataDiagnostics` summary across ``points``."""
    seq = tuple(points)
    total = len(seq)
    obs = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.OBSERVED_ORIGINAL)
    fb = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.CONTRACTUAL_FALLBACK)
    imp = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.ANALYTICAL_IMPUTATION)
    proj = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.MODEL_PROJECTION)
    scen = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.SYNTHETIC_SCENARIO)
    unres = sum(1 for p in seq if p.resolution_category is ValueResolutionCategory.UNRESOLVED_MISSING)
    la = sum(1 for p in seq if p.introduces_lookahead_bias)
    pend = sum(1 for p in seq if p.is_pending)
    skip = sum(1 for p in seq if p.is_skipped)
    manual = sum(1 for p in seq if p.requires_manual_decision)
    imp_flag = sum(1 for p in seq if p.is_imputed)

    return MissingDataDiagnostics(
        total_count=total,
        observed_original_count=obs,
        contractual_fallback_count=fb,
        analytical_imputation_count=imp,
        model_projection_count=proj,
        synthetic_scenario_count=scen,
        unresolved_missing_count=unres,
        lookahead_biased_count=la,
        pending_count=pend,
        skipped_count=skip,
        awaiting_manual_decision_count=manual,
        observed_ratio=(Decimal(obs) / Decimal(total)) if total > 0 else _ZERO,
        imputed_ratio=(Decimal(imp_flag) / Decimal(total)) if total > 0 else _ZERO,
    )

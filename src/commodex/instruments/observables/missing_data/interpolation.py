"""Explicit Decimal interpolation missing-data policy with look-ahead guard (Section 39.1 & 39.2)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum

from .types import (
    ContractualPolicyViolationError,
    DataSlot,
    LookaheadBiasError,
    MissingDataContext,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _observed_point,
)

__all__ = (
    "InterpolationMethod",
    "apply_interpolation",
)


class InterpolationMethod(StrEnum):
    """Explicit deterministic interpolation rules using exact Decimal arithmetic."""

    TIME_WEIGHTED_LINEAR = "time_weighted_linear"
    STEP_INDEX_LINEAR = "step_index_linear"
    MIDPOINT = "midpoint"


def apply_interpolation(
    slots: Sequence[DataSlot],
    *,
    method: InterpolationMethod | str = InterpolationMethod.TIME_WEIGHTED_LINEAR,
    allow_lookahead: bool = False,
    max_gap_steps: int | None = None,
    context: MissingDataContext | str = MissingDataContext.ANALYTICAL_RESEARCH,
    explicitly_permitted_by_contract: bool = False,
) -> tuple[ResolvedDataPoint, ...]:
    """Interpolate missing slots between bracketing observations — requires explicit ``allow_lookahead=True`` (Section 39.2)."""
    m = method if isinstance(method, InterpolationMethod) else InterpolationMethod(str(method))
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    if ctx in (
        MissingDataContext.CONTRACTUAL_FIXING,
        MissingDataContext.PHYSICAL_SETTLEMENT,
    ) and not explicitly_permitted_by_contract:
        raise ContractualPolicyViolationError(
            f"INTERPOLATE is prohibited in {ctx.value} context unless explicitly_permitted_by_contract=True"
        )
    if ctx is MissingDataContext.HISTORICAL_BACKTEST and not allow_lookahead:
        raise LookaheadBiasError(
            "INTERPOLATE uses later observations and introduces look-ahead bias into historical backtests"
        )
    if not allow_lookahead:
        raise LookaheadBiasError(
            "INTERPOLATE uses future bracketing observations and requires explicit allow_lookahead=True"
        )
    if max_gap_steps is not None and (isinstance(max_gap_steps, bool) or max_gap_steps < 1):
        raise ValueError("max_gap_steps must be a positive integer or None")

    seq = tuple(slots)
    n = len(seq)
    cat = (
        ValueResolutionCategory.CONTRACTUAL_FALLBACK
        if explicitly_permitted_by_contract
        else ValueResolutionCategory.ANALYTICAL_IMPUTATION
    )

    out: list[ResolvedDataPoint] = []
    for i, s in enumerate(seq):
        if not s.is_missing:
            out.append(_observed_point(s))
            continue

        # Find nearest left and right observed brackets
        left_idx = next((j for j in range(i - 1, -1, -1) if not seq[j].is_missing), None)
        right_idx = next((j for j in range(i + 1, n) if not seq[j].is_missing), None)

        if left_idx is None or right_idx is None:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.INTERPOLATE,
                    reason="Missing slot lacks bracketing observed endpoints (extrapolation prohibited)",
                    metadata=s.metadata,
                )
            )
            continue

        gap_len = right_idx - left_idx - 1
        if max_gap_steps is not None and gap_len > max_gap_steps:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.INTERPOLATE,
                    reason=f"Gap length ({gap_len}) exceeds max_gap_steps ({max_gap_steps})",
                    metadata=s.metadata,
                )
            )
            continue

        left = seq[left_idx]
        right = seq[right_idx]
        assert left.value is not None and right.value is not None
        if left.unit != right.unit or left.currency != right.currency:
            raise ValueError("Cannot interpolate across mismatched units or currencies")

        if m is InterpolationMethod.MIDPOINT:
            val = (left.value + right.value) / Decimal("2")
        elif m is InterpolationMethod.STEP_INDEX_LINEAR:
            frac = Decimal(i - left_idx) / Decimal(right_idx - left_idx)
            val = left.value + frac * (right.value - left.value)
        else:
            total_us = Decimal(int((right.timestamp - left.timestamp).total_seconds() * 1_000_000))
            if total_us <= 0:
                val = (left.value + right.value) / Decimal("2")
            else:
                part_us = Decimal(int((s.timestamp - left.timestamp).total_seconds() * 1_000_000))
                frac = part_us / total_us
                val = left.value + frac * (right.value - left.value)

        out.append(
            ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=val,
                unit=left.unit,
                currency=left.currency,
                resolution_category=cat,
                strategy_applied=MissingDataStrategy.INTERPOLATE,
                source_slot_ids=(left.slot_id, right.slot_id),
                is_imputed=True,
                introduces_lookahead_bias=True,
                reason=f"Interpolated ({m.value}) between {left.slot_id} and {right.slot_id}",
                metadata=s.metadata,
            )
        )

    return tuple(out)

"""BACKWARD_FILL missing-data policy with strict look-ahead bias enforcement (Section 39.1 & 39.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from .types import (
    ContractualPolicyViolationError,
    DataSlot,
    LookaheadBiasError,
    MissingDataContext,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _non_negative_timedelta,
    _observed_point,
)

__all__ = ("apply_backward_fill",)


def apply_backward_fill(
    slots: Sequence[DataSlot],
    *,
    allow_lookahead: bool = False,
    max_gap_steps: int | None = None,
    max_fill_age: timedelta | None = None,
    context: MissingDataContext | str = MissingDataContext.ANALYTICAL_RESEARCH,
) -> tuple[ResolvedDataPoint, ...]:
    """Fill missing slots using a later observation — requires explicit ``allow_lookahead=True`` (Section 39.2).

    Always rejected in ``CONTRACTUAL_FIXING``, ``PHYSICAL_SETTLEMENT``, and
    ``HISTORICAL_BACKTEST`` contexts to prevent look-ahead bias, and always tags
    filled entries with ``ValueResolutionCategory.ANALYTICAL_IMPUTATION`` and
    ``introduces_lookahead_bias=True``.
    """
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    if ctx in (
        MissingDataContext.CONTRACTUAL_FIXING,
        MissingDataContext.PHYSICAL_SETTLEMENT,
        MissingDataContext.HISTORICAL_BACKTEST,
    ):
        raise ContractualPolicyViolationError(
            f"BACKWARD_FILL is prohibited in {ctx.value} context due to look-ahead bias"
        )
    if not allow_lookahead:
        raise LookaheadBiasError(
            "BACKWARD_FILL introduces look-ahead bias and requires explicit allow_lookahead=True"
        )
    if max_gap_steps is not None and (isinstance(max_gap_steps, bool) or max_gap_steps < 1):
        raise ValueError("max_gap_steps must be a positive integer or None")
    max_age = _non_negative_timedelta(max_fill_age, "max_fill_age") if max_fill_age is not None else None

    seq = tuple(slots)
    out: list[ResolvedDataPoint | None] = [None] * len(seq)
    next_observed: DataSlot | None = None
    consecutive = 0

    for idx in range(len(seq) - 1, -1, -1):
        s = seq[idx]
        if not s.is_missing:
            next_observed = s
            consecutive = 0
            out[idx] = _observed_point(s)
            continue

        consecutive += 1
        can_fill = next_observed is not None
        if can_fill and max_gap_steps is not None and consecutive > max_gap_steps:
            can_fill = False
        if can_fill and max_age is not None and next_observed is not None:
            if (next_observed.timestamp - s.timestamp) > max_age:
                can_fill = False

        if can_fill and next_observed is not None:
            out[idx] = ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=next_observed.value,
                unit=next_observed.unit,
                currency=next_observed.currency,
                resolution_category=ValueResolutionCategory.ANALYTICAL_IMPUTATION,
                strategy_applied=MissingDataStrategy.BACKWARD_FILL,
                source_slot_ids=(next_observed.slot_id,),
                is_imputed=True,
                introduces_lookahead_bias=True,
                reason=f"Backward-filled from later observation {next_observed.slot_id} (look-ahead)",
                metadata=s.metadata,
            )
        else:
            out[idx] = ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=None,
                unit=s.unit,
                currency=s.currency,
                resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                strategy_applied=MissingDataStrategy.BACKWARD_FILL,
                reason="No eligible later observation within backward-fill bounds",
                metadata=s.metadata,
            )

    return tuple(p for p in out if p is not None)

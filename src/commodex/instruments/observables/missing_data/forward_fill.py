"""FORWARD_FILL missing-data policy with strict contractual guardrails (Section 39.1 & 39.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from .types import (
    ContractualPolicyViolationError,
    DataSlot,
    MissingDataContext,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _non_negative_timedelta,
    _observed_point,
)

__all__ = ("apply_forward_fill",)


def apply_forward_fill(
    slots: Sequence[DataSlot],
    *,
    max_gap_steps: int | None = None,
    max_fill_age: timedelta | None = None,
    context: MissingDataContext | str = MissingDataContext.ANALYTICAL_RESEARCH,
    explicitly_permitted_by_contract: bool = False,
) -> tuple[ResolvedDataPoint, ...]:
    """Carry forward an eligible prior observed value with explicit provenance tagging (Section 39.1 & 39.2).

    Blocked by default for ``CONTRACTUAL_FIXING`` and ``PHYSICAL_SETTLEMENT``
    unless ``explicitly_permitted_by_contract=True``.
    """
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    if ctx in (MissingDataContext.CONTRACTUAL_FIXING, MissingDataContext.PHYSICAL_SETTLEMENT) and not explicitly_permitted_by_contract:
        raise ContractualPolicyViolationError(
            f"FORWARD_FILL is prohibited for {ctx.value} unless explicitly_permitted_by_contract=True"
        )
    if max_gap_steps is not None and (isinstance(max_gap_steps, bool) or max_gap_steps < 1):
        raise ValueError("max_gap_steps must be a positive integer or None")
    max_age = _non_negative_timedelta(max_fill_age, "max_fill_age") if max_fill_age is not None else None

    cat = (
        ValueResolutionCategory.CONTRACTUAL_FALLBACK
        if explicitly_permitted_by_contract
        else ValueResolutionCategory.ANALYTICAL_IMPUTATION
    )

    out: list[ResolvedDataPoint] = []
    last_observed: DataSlot | None = None
    consecutive = 0

    for s in slots:
        if not s.is_missing:
            last_observed = s
            consecutive = 0
            out.append(_observed_point(s))
            continue

        consecutive += 1
        can_fill = last_observed is not None
        if can_fill and max_gap_steps is not None and consecutive > max_gap_steps:
            can_fill = False
        if can_fill and max_age is not None and last_observed is not None:
            if (s.timestamp - last_observed.timestamp) > max_age:
                can_fill = False

        if can_fill and last_observed is not None:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=last_observed.value,
                    unit=last_observed.unit,
                    currency=last_observed.currency,
                    resolution_category=cat,
                    strategy_applied=MissingDataStrategy.FORWARD_FILL,
                    source_slot_ids=(last_observed.slot_id,),
                    is_imputed=True,
                    introduces_lookahead_bias=False,
                    reason=f"Forward-filled from {last_observed.slot_id}",
                    metadata=s.metadata,
                )
            )
        else:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.FORWARD_FILL,
                    reason="No eligible prior observation within forward-fill bounds",
                    metadata=s.metadata,
                )
            )

    return tuple(out)

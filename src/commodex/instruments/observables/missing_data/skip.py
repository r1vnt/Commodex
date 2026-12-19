"""SKIP missing-data policy excluding missing slots only where contractually permitted (Section 39.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .types import (
    ContractualPolicyViolationError,
    DataSlot,
    MissingDataContext,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _observed_point,
)

__all__ = (
    "SkipPolicyResult",
    "apply_skip_policy",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SkipPolicyResult:
    """Output of applying the ``SKIP`` strategy with explicit audit of excluded slots."""

    retained_points: tuple[ResolvedDataPoint, ...]
    skipped_points: tuple[ResolvedDataPoint, ...]
    skipped_slot_ids: tuple[str, ...]


def apply_skip_policy(
    slots: Sequence[DataSlot],
    *,
    contract_permits_skip: bool = False,
    context: MissingDataContext | str = MissingDataContext.CONTRACTUAL_FIXING,
) -> SkipPolicyResult:
    """Exclude missing slots when permitted, preserving an explicit audit list of skipped slots."""
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    if ctx in (MissingDataContext.CONTRACTUAL_FIXING, MissingDataContext.PHYSICAL_SETTLEMENT) and not contract_permits_skip:
        raise ContractualPolicyViolationError(
            f"SKIP policy is not permitted in {ctx.value} context unless contract_permits_skip=True"
        )

    retained: list[ResolvedDataPoint] = []
    skipped: list[ResolvedDataPoint] = []

    for s in slots:
        if not s.is_missing:
            retained.append(_observed_point(s))
        else:
            skipped.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.SKIP,
                    is_skipped=True,
                    reason="Missing slot skipped under authorised SKIP policy",
                    metadata=s.metadata,
                )
            )

    return SkipPolicyResult(
        retained_points=tuple(retained),
        skipped_points=tuple(skipped),
        skipped_slot_ids=tuple(p.slot_id for p in skipped),
    )

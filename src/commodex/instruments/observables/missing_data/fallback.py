"""Ordered missing-data fallback waterfall across all nine Section 39.1 strategies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from ...specifications.identifiers import _text
from .backward_fill import apply_backward_fill
from .defer import apply_defer_policy
from .error import apply_error_policy
from .forward_fill import apply_forward_fill
from .interpolation import InterpolationMethod, apply_interpolation
from .skip import apply_skip_policy
from .substitution import SubstituteValue, apply_estimate, apply_substitution
from .types import (
    DataSlot,
    MissingDataContext,
    MissingDataError,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _exact_decimal_opt,
    _observed_point,
)

__all__ = (
    "ManualResolutionDecision",
    "FallbackStep",
    "FallbackChain",
    "apply_fallback_chain",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ManualResolutionDecision:
    """Externally supplied manual resolution decision for a missing requirement."""

    decision_id: str
    decided_by: str
    value: Decimal | None
    resolution_category: ValueResolutionCategory | str = ValueResolutionCategory.CONTRACTUAL_FALLBACK
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))
        object.__setattr__(self, "decided_by", _text(self.decided_by, "decided_by"))
        object.__setattr__(self, "value", _exact_decimal_opt(self.value, "value"))
        cat = (
            self.resolution_category
            if isinstance(self.resolution_category, ValueResolutionCategory)
            else ValueResolutionCategory(str(self.resolution_category))
        )
        if cat is ValueResolutionCategory.OBSERVED_ORIGINAL:
            raise ValueError("Manual resolution cannot claim ValueResolutionCategory.OBSERVED_ORIGINAL")
        object.__setattr__(self, "resolution_category", cat)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))


@dataclass(frozen=True, slots=True, kw_only=True)
class FallbackStep:
    """Single step in an ordered missing-data fallback waterfall."""

    strategy: MissingDataStrategy | str
    max_gap_steps: int | None = None
    max_fill_age: timedelta | None = None
    interpolation_method: InterpolationMethod = InterpolationMethod.TIME_WEIGHTED_LINEAR
    explicitly_permitted_by_contract: bool = False
    allow_lookahead: bool = False

    def __post_init__(self) -> None:
        st = self.strategy if isinstance(self.strategy, MissingDataStrategy) else MissingDataStrategy(str(self.strategy))
        object.__setattr__(self, "strategy", st)


@dataclass(frozen=True, slots=True, kw_only=True)
class FallbackChain:
    """Ordered fallback policy chain.

    Defaults to strict ``(FallbackStep(strategy=MissingDataStrategy.ERROR),)``
    for contractual fixings when no fallback is supplied.
    """

    steps: tuple[FallbackStep, ...] = (FallbackStep(strategy=MissingDataStrategy.ERROR),)

    def __post_init__(self) -> None:
        items = tuple(self.steps)
        if not items:
            raise ValueError("FallbackChain.steps must contain at least one FallbackStep")
        for step in items:
            if not isinstance(step, FallbackStep):
                raise TypeError("All steps must be FallbackStep instances")
        object.__setattr__(self, "steps", items)


def apply_fallback_chain(
    slots: Sequence[DataSlot],
    *,
    chain: FallbackChain | None = None,
    context: MissingDataContext | str = MissingDataContext.CONTRACTUAL_FIXING,
    substitutes: Mapping[str, SubstituteValue] | None = None,
    estimates: Mapping[str, SubstituteValue] | None = None,
    manual_decisions: Mapping[str, ManualResolutionDecision] | None = None,
) -> tuple[ResolvedDataPoint, ...]:
    """Resolve missing slots through an ordered :class:`FallbackChain` across all 9 Section 39.1 strategies."""
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    eff_chain = chain if chain is not None else FallbackChain()
    seq = tuple(slots)
    resolved: dict[str, ResolvedDataPoint] = {
        s.slot_id: _observed_point(s) for s in seq if not s.is_missing
    }
    unresolved_ids = [s.slot_id for s in seq if s.is_missing]

    for step in eff_chain.steps:
        if not unresolved_ids:
            break
        strat = step.strategy

        if strat is MissingDataStrategy.ERROR:
            remaining_slots = [s for s in seq if s.slot_id in unresolved_ids]
            apply_error_policy(remaining_slots)

        elif strat is MissingDataStrategy.DEFER:
            deferred = apply_defer_policy([s for s in seq if s.slot_id in unresolved_ids])
            for p in deferred:
                resolved[p.slot_id] = p
            unresolved_ids = []

        elif strat is MissingDataStrategy.SKIP:
            res_skip = apply_skip_policy(
                [s for s in seq if s.slot_id in unresolved_ids],
                contract_permits_skip=step.explicitly_permitted_by_contract,
                context=ctx,
            )
            for p in res_skip.skipped_points:
                resolved[p.slot_id] = p
            unresolved_ids = []

        elif strat is MissingDataStrategy.SUBSTITUTE:
            sub_pts = apply_substitution(seq, substitutes=substitutes or {})
            for p in sub_pts:
                if p.slot_id in unresolved_ids and not p.is_unresolved:
                    resolved[p.slot_id] = p
            unresolved_ids = [sid for sid in unresolved_ids if sid not in resolved]

        elif strat is MissingDataStrategy.ESTIMATE:
            est_pts = apply_estimate(seq, estimates=estimates or {})
            for p in est_pts:
                if p.slot_id in unresolved_ids and not p.is_unresolved:
                    resolved[p.slot_id] = p
            unresolved_ids = [sid for sid in unresolved_ids if sid not in resolved]

        elif strat is MissingDataStrategy.FORWARD_FILL:
            ff_pts = apply_forward_fill(
                seq,
                max_gap_steps=step.max_gap_steps,
                max_fill_age=step.max_fill_age,
                context=ctx,
                explicitly_permitted_by_contract=step.explicitly_permitted_by_contract,
            )
            for p in ff_pts:
                if p.slot_id in unresolved_ids and not p.is_unresolved:
                    resolved[p.slot_id] = p
            unresolved_ids = [sid for sid in unresolved_ids if sid not in resolved]

        elif strat is MissingDataStrategy.BACKWARD_FILL:
            bf_pts = apply_backward_fill(
                seq,
                allow_lookahead=step.allow_lookahead,
                max_gap_steps=step.max_gap_steps,
                max_fill_age=step.max_fill_age,
                context=ctx,
            )
            for p in bf_pts:
                if p.slot_id in unresolved_ids and not p.is_unresolved:
                    resolved[p.slot_id] = p
            unresolved_ids = [sid for sid in unresolved_ids if sid not in resolved]

        elif strat is MissingDataStrategy.INTERPOLATE:
            ip_pts = apply_interpolation(
                seq,
                method=step.interpolation_method,
                allow_lookahead=step.allow_lookahead,
                max_gap_steps=step.max_gap_steps,
                context=ctx,
                explicitly_permitted_by_contract=step.explicitly_permitted_by_contract,
            )
            for p in ip_pts:
                if p.slot_id in unresolved_ids and not p.is_unresolved:
                    resolved[p.slot_id] = p
            unresolved_ids = [sid for sid in unresolved_ids if sid not in resolved]

        elif strat is MissingDataStrategy.MANUAL_RESOLUTION:
            decisions = manual_decisions or {}
            still_open: list[str] = []
            for s in seq:
                if s.slot_id not in unresolved_ids:
                    continue
                dec = decisions.get(s.slot_id)
                if dec is not None and dec.value is not None:
                    resolved[s.slot_id] = ResolvedDataPoint(
                        slot_id=s.slot_id,
                        observable_reference=s.observable_reference,
                        timestamp=s.timestamp,
                        value=dec.value,
                        unit=s.unit,
                        currency=s.currency,
                        resolution_category=dec.resolution_category,
                        strategy_applied=MissingDataStrategy.MANUAL_RESOLUTION,
                        source_slot_ids=(dec.decision_id,),
                        is_imputed=False,
                        introduces_lookahead_bias=False,
                        requires_manual_decision=False,
                        reason=f"Manual resolution by {dec.decided_by}: {dec.reason}",
                        metadata={**dict(s.metadata), "decided_by": dec.decided_by},
                    )
                else:
                    resolved[s.slot_id] = ResolvedDataPoint(
                        slot_id=s.slot_id,
                        observable_reference=s.observable_reference,
                        timestamp=s.timestamp,
                        value=None,
                        unit=s.unit,
                        currency=s.currency,
                        resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                        strategy_applied=MissingDataStrategy.MANUAL_RESOLUTION,
                        requires_manual_decision=True,
                        reason="Awaiting externally supplied manual resolution decision",
                        metadata=s.metadata,
                    )
                    still_open.append(s.slot_id)
            unresolved_ids = still_open

    # Any slot still not placed in resolved remains explicitly UNRESOLVED_MISSING
    for s in seq:
        if s.slot_id not in resolved:
            if ctx in (MissingDataContext.CONTRACTUAL_FIXING, MissingDataContext.PHYSICAL_SETTLEMENT):
                raise MissingDataError(f"Unresolved contractual observation slot {s.slot_id!r} after fallback chain")
            resolved[s.slot_id] = ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=None,
                unit=s.unit,
                currency=s.currency,
                resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                reason="Unresolved after fallback chain",
                metadata=s.metadata,
            )

    return tuple(resolved[s.slot_id] for s in seq)

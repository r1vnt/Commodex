"""Soft barrier payoff with graduated knock-in / knock-out proportion across a barrier band (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseBarrierPayoff
from .discrete import extract_barrier_path, is_monitoring_complete
from .rebates import RebateOutcome, resolve_rebate
from .trigger_state import (
    BarrierAction,
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    resolve_prior_or_external_trigger,
)

__all__ = ("SoftBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class SoftBarrierPayoff(BaseBarrierPayoff):
    """Graduated barrier payoff scaling survival/activation linearly over ``[barrier_low, barrier_high]``.

    - For an ``UP`` soft barrier: extreme = ``max(S)``; ``breach_fraction = clamp((max(S) - low) / (high - low), 0, 1)``.
    - For a ``DOWN`` soft barrier: extreme = ``min(S)``; ``breach_fraction = clamp((high - min(S)) / (high - low), 0, 1)``.
    - For ``KNOCK_OUT``: active proportion = ``1 - breach_fraction``; rebate proportion = ``breach_fraction``.
    - For ``KNOCK_IN``: active proportion = ``breach_fraction``; rebate proportion = ``1 - breach_fraction``.
    """

    path_key: str
    barrier_low: Decimal
    barrier_high: Decimal
    direction: BarrierDirection = BarrierDirection.UP

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        lo = _exact_decimal(self.barrier_low, "barrier_low")
        hi = _exact_decimal(self.barrier_high, "barrier_high")
        if hi <= lo:
            raise ValueError(f"barrier_high ({hi}) must strictly exceed barrier_low ({lo})")
        object.__setattr__(self, "barrier_low", lo)
        object.__setattr__(self, "barrier_high", hi)
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:soft_path",
                dependency_kind="observable",
                target_reference=self.path_key,
            ),
            *self.underlying_payoff.get_dependencies(),
        )

    def evaluate_trigger(self, context: Any) -> BarrierTriggerState:
        prior = resolve_prior_or_external_trigger(context, external_event_key=self.external_event_key)
        if prior is not None:
            return prior

        obs = extract_barrier_path(context, self.path_key)
        if obs is None or not obs:
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="soft_barrier",
                detail=f"missing_observations:{self.path_key}",
            )

        band = self.barrier_high - self.barrier_low
        if self.direction is BarrierDirection.UP:
            extreme = max(pt.value for pt in obs)
            raw_frac = (extreme - self.barrier_low) / band
        else:
            extreme = min(pt.value for pt in obs)
            raw_frac = (self.barrier_high - extreme) / band

        frac = Decimal("0") if raw_frac <= Decimal("0") else (Decimal("1") if raw_frac >= Decimal("1") else raw_frac)

        # Full breach (frac == 1) is terminal even while open; partial/zero requires monitoring completion
        if frac == Decimal("1"):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.TRIGGERED,
                trigger_price=extreme,
                breach_fraction=Decimal("1"),
                source="soft_barrier",
                detail="soft_barrier_fully_breached",
            )

        if not is_monitoring_complete(context, self.path_key):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                trigger_price=extreme,
                breach_fraction=frac,
                source="soft_barrier",
                detail="soft_barrier_monitoring_open",
            )

        status = BarrierTriggerStatus.TRIGGERED if frac > Decimal("0") else BarrierTriggerStatus.NOT_TRIGGERED
        return BarrierTriggerState(
            status=status,
            trigger_price=extreme,
            breach_fraction=frac,
            source="soft_barrier",
            detail=f"soft_barrier_fraction={format(frac.normalize(), 'f')}",
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        trigger = self.evaluate_trigger(context)
        if trigger.status is BarrierTriggerStatus.INDETERMINATE:
            return self._apply_barrier_action(context, trigger)

        frac = trigger.breach_fraction
        active_prop = (Decimal("1") - frac) if self.action is BarrierAction.KNOCK_OUT else frac
        rebate_prop = Decimal("1") - active_prop

        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            barrier_triggered=(frac > Decimal("0")),
            values={"breach_fraction": frac, "active_proportion": active_prop},
        )

        under_val = Decimal("0")
        comp_results: tuple[PayoffResult, ...] = ()
        if active_prop > Decimal("0"):
            u_res: PayoffResult = self.underlying_payoff.evaluate(context)
            comp_results = (u_res,)
            if u_res.status is not EvaluationStatus.COMPLETE or u_res.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=u_res.status,
                    mode=mode,
                    value=None,
                    currency=self.currency,
                    component_results=comp_results,
                    resulting_state=state,
                    unresolved_requirements=u_res.unresolved_requirements,
                )
            under_val = u_res.value * active_prop

        reb_val = Decimal("0")
        if self.rebate is not None and rebate_prop > Decimal("0"):
            reb_out, reb_missing = resolve_rebate(self.rebate, context, payable=True, trigger_time=trigger.triggered_at)
            if reb_missing:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    mode=mode,
                    value=None,
                    currency=self.currency,
                    resulting_state=state,
                    unresolved_requirements=reb_missing,
                )
            if isinstance(reb_out, RebateOutcome) and reb_out.payable:
                reb_val = reb_out.amount * rebate_prop

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=under_val + reb_val,
            currency=self.currency,
            unit=self.currency,
            component_results=comp_results,
            resulting_state=state,
            diagnostics=(
                f"barrier_action={self.action.value}",
                f"breach_fraction={format(frac.normalize(), 'f')}",
                f"active_proportion={format(active_prop.normalize(), 'f')}",
            ),
        )

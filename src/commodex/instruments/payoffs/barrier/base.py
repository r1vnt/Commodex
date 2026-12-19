"""Shared composable base class for all Commodex barrier payoffs (Section 11)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import (
    BoundaryTreatment,
    EvaluationStatus,
    ObservationTreatment,
    PayoffOutcomeType,
)
from ..linear.base import _extract_mode, _normalize_ccy
from ..types import PayoffDependency, PayoffResult, PayoffState
from .continuous import evaluate_continuous_barrier
from .discrete import evaluate_discrete_barrier
from .rebates import RebateOutcome, RebateSpec, resolve_rebate
from .trigger_state import (
    BarrierAction,
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
)

__all__ = ("BaseBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class BaseBarrierPayoff(NonLinearPayoff):
    """Composable immutable barrier payoff wrapping any underlying :class:`BasePayoff` (Section 11)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.CONTINGENT,
            PayoffCapability.STATE_DEPENDENT,
        }
    )

    underlying_payoff: BasePayoff
    currency: str
    action: BarrierAction
    monitoring: ObservationTreatment = ObservationTreatment.DISCRETE
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    rebate: RebateSpec | None = None
    external_event_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.underlying_payoff, BasePayoff):
            raise TypeError("underlying_payoff must be a BasePayoff instance")
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        act = self.action if isinstance(self.action, BarrierAction) else BarrierAction(str(self.action))
        object.__setattr__(self, "action", act)
        mon = (
            self.monitoring
            if isinstance(self.monitoring, ObservationTreatment)
            else ObservationTreatment(str(self.monitoring))
        )
        object.__setattr__(self, "monitoring", mon)
        bnd = (
            self.boundary
            if isinstance(self.boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary))
        )
        object.__setattr__(self, "boundary", bnd)
        if self.rebate is not None and not isinstance(self.rebate, RebateSpec):
            raise TypeError("rebate must be a RebateSpec or None")
        if self.external_event_key is not None:
            object.__setattr__(self, "external_event_key", _text(self.external_event_key, "external_event_key"))

    def evaluate_trigger(self, context: Any) -> BarrierTriggerState:
        """Assess the barrier trigger state for ``context``."""
        raise NotImplementedError

    def _eval_single_barrier(
        self,
        *,
        context: Any,
        path_key: str,
        barrier_level: Decimal,
        direction: BarrierDirection,
        boundary: BoundaryTreatment | None = None,
    ) -> BarrierTriggerState:
        bnd = boundary or self.boundary
        if self.monitoring is ObservationTreatment.CONTINUOUS:
            return evaluate_continuous_barrier(
                context=context,
                path_key=path_key,
                barrier_level=barrier_level,
                direction=direction,
                boundary=bnd,
                external_event_key=self.external_event_key,
            )
        return evaluate_discrete_barrier(
            context=context,
            path_key=path_key,
            barrier_level=barrier_level,
            direction=direction,
            boundary=bnd,
            external_event_key=self.external_event_key,
        )

    def _apply_barrier_action(
        self,
        context: Any,
        trigger: BarrierTriggerState,
    ) -> PayoffResult:
        mode = _extract_mode(context)
        as_of = getattr(context, "effective_at", None) or datetime(1970, 1, 1, tzinfo=timezone.utc)

        base_diag = [
            f"barrier_action={self.action.value}",
            f"barrier_status={trigger.status.value}",
            f"barrier_source={trigger.source}",
            f"barrier_detail={trigger.detail}",
        ]
        if trigger.trigger_price is not None:
            base_diag.append(f"trigger_price={format(trigger.trigger_price.normalize(), 'f')}")

        if trigger.status is BarrierTriggerStatus.INDETERMINATE:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(f"barrier:{self.payoff_id}",),
                diagnostics=tuple(base_diag),
            )

        # Determine whether underlying payoff is active vs knocked out / unactivated
        if self.action is BarrierAction.KNOCK_OUT:
            underlying_active = not trigger.is_triggered
            rebate_payable = trigger.is_triggered
        else:
            # KNOCK_IN
            underlying_active = trigger.is_triggered
            rebate_payable = not trigger.is_triggered

        state = PayoffState(
            state_id=f"{self.payoff_id}:state",
            as_of=as_of,
            barrier_triggered=trigger.is_triggered,
            values={"breach_fraction": trigger.breach_fraction},
        )

        if underlying_active:
            under_res: PayoffResult = self.underlying_payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=under_res.status,
                outcome_type=under_res.outcome_type,
                mode=under_res.mode,
                value=under_res.value,
                quantity=under_res.quantity,
                currency=under_res.currency or self.currency,
                unit=under_res.unit,
                component_results=(under_res,),
                resulting_state=state,
                unresolved_requirements=under_res.unresolved_requirements,
                diagnostics=(*base_diag, "underlying_active=true", *under_res.diagnostics),
            )

        # Underlying is knocked out / not knocked in -> check rebate!
        rebate_out, reb_missing = resolve_rebate(
            self.rebate,
            context,
            payable=rebate_payable,
            trigger_time=trigger.triggered_at,
        )
        if reb_missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=None,
                currency=self.currency,
                resulting_state=state,
                unresolved_requirements=reb_missing,
                diagnostics=(*base_diag, "underlying_active=false"),
            )

        if isinstance(rebate_out, RebateOutcome) and rebate_out.payable:
            reb_diag = (
                *base_diag,
                "underlying_active=false",
                "rebate_paid=true",
                f"rebate_timing={rebate_out.timing.value}",
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=mode,
                value=rebate_out.amount,
                currency=rebate_out.currency,
                unit=rebate_out.currency,
                resulting_state=state,
                diagnostics=reb_diag,
            )

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=mode,
            value=Decimal("0"),
            currency=self.currency,
            unit=self.currency,
            resulting_state=state,
            diagnostics=(*base_diag, "underlying_active=false", "rebate_paid=false"),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        trigger = self.evaluate_trigger(context)
        return self._apply_barrier_action(context, trigger)

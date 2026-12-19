"""No-touch digital payoff paying iff barrier is never breached over the full monitoring window (Section 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import BoundaryTreatment
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, DigitalPayoutSpec, DigitalSettlementTiming
from .threshold import (
    MonitoringStyle,
    ThresholdCondition,
    ThresholdDirection,
    TriggerStatus,
    evaluate_threshold,
)

__all__ = ("NoTouchPayoff",)


@dataclass(frozen=True, kw_only=True)
class NoTouchPayoff(BaseDigitalPayoff):
    """Pays ``payout`` iff the barrier is NOT breached across the entire monitoring window.

    Immediate knock-out (``NOT_TRIGGERED``, pays 0) as soon as any breach is observed;
    returns ``UNRESOLVED`` while window remains open without breach.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.CONTINGENT,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    path_key: str
    barrier_level: Decimal
    breach_direction: ThresholdDirection = ThresholdDirection.ABOVE
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    monitoring: MonitoringStyle = MonitoringStyle.DISCRETE
    payout: DigitalPayoutSpec
    settlement_timing: DigitalSettlementTiming = DigitalSettlementTiming.DEFERRED

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = (
            self.breach_direction
            if isinstance(self.breach_direction, ThresholdDirection)
            else ThresholdDirection(str(self.breach_direction))
        )
        if d not in (ThresholdDirection.ABOVE, ThresholdDirection.BELOW):
            raise ValueError("NoTouchPayoff.breach_direction must be ABOVE or BELOW")
        object.__setattr__(self, "breach_direction", d)
        b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
        object.__setattr__(self, "boundary", b)
        m = self.monitoring if isinstance(self.monitoring, MonitoringStyle) else MonitoringStyle(str(self.monitoring))
        if m is MonitoringStyle.TERMINAL:
            raise ValueError("NoTouchPayoff requires DISCRETE or CONTINUOUS monitoring")
        object.__setattr__(self, "monitoring", m)
        if not isinstance(self.payout, DigitalPayoutSpec):
            raise TypeError("payout must be a DigitalPayoutSpec")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path",
                dependency_kind="observable",
                target_reference=self.path_key,
            )
        ]
        if self.payout.amount_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:payout",
                    dependency_kind="parameter",
                    target_reference=self.payout.amount_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        breach_cond = ThresholdCondition(
            observable_key=self.path_key,
            level=self.barrier_level,
            direction=self.breach_direction,
            boundary=self.boundary,
            monitoring=self.monitoring,
        )
        breach_ev = evaluate_threshold(breach_cond, context)

        # Invert breach status cleanly under 3-valued logic:
        # breach TRIGGERED -> no-touch knocked out (NOT_TRIGGERED)
        # breach NOT_TRIGGERED (window complete without breach) -> no-touch TRIGGERED (pays!)
        # breach UNCONFIRMED -> UNCONFIRMED
        if breach_ev.status is TriggerStatus.TRIGGERED:
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.NOT_TRIGGERED,
                payout_amount=Decimal("0"),
                mode=mode,
                extra_diagnostics=("no_touch_status=knocked_out", f"monitoring={self.monitoring.value}"),
                context=context,
            )
        if breach_ev.status is TriggerStatus.UNCONFIRMED:
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.UNCONFIRMED,
                payout_amount=None,
                mode=mode,
                unresolved=breach_ev.unresolved_keys,
                extra_diagnostics=("no_touch_status=monitoring_open", f"monitoring={self.monitoring.value}"),
                context=context,
            )

        amt, ok = self.payout.resolve(context)
        return self._build_cash_digital_result(
            trigger_status=TriggerStatus.TRIGGERED,
            payout_amount=amt if ok else None,
            mode=mode,
            unresolved=() if ok else (self.payout.amount_reference or "payout_amount",),
            extra_diagnostics=("no_touch_status=survived", f"monitoring={self.monitoring.value}"),
            context=context,
        )

"""One-touch digital payoff triggering immediately on first barrier hit across discrete/continuous path (Section 10.4)."""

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

__all__ = ("OneTouchPayoff",)


@dataclass(frozen=True, kw_only=True)
class OneTouchPayoff(BaseDigitalPayoff):
    """Pays ``payout`` if barrier is touched at least once during monitoring (UNCONFIRMED while open without hit)."""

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
    direction: ThresholdDirection = ThresholdDirection.ABOVE
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    monitoring: MonitoringStyle = MonitoringStyle.DISCRETE
    payout: DigitalPayoutSpec
    settlement_timing: DigitalSettlementTiming = DigitalSettlementTiming.IMMEDIATE

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = self.direction if isinstance(self.direction, ThresholdDirection) else ThresholdDirection(str(self.direction))
        if d not in (ThresholdDirection.ABOVE, ThresholdDirection.BELOW):
            raise ValueError("OneTouchPayoff.direction must be ABOVE or BELOW")
        object.__setattr__(self, "direction", d)
        b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
        object.__setattr__(self, "boundary", b)
        m = self.monitoring if isinstance(self.monitoring, MonitoringStyle) else MonitoringStyle(str(self.monitoring))
        if m is MonitoringStyle.TERMINAL:
            raise ValueError("OneTouchPayoff requires DISCRETE or CONTINUOUS monitoring")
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
        cond = ThresholdCondition(
            observable_key=self.path_key,
            level=self.barrier_level,
            direction=self.direction,
            boundary=self.boundary,
            monitoring=self.monitoring,
        )
        ev = evaluate_threshold(cond, context)
        if ev.status is TriggerStatus.TRIGGERED:
            amt, ok = self.payout.resolve(context)
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.TRIGGERED,
                payout_amount=amt if ok else None,
                mode=mode,
                unresolved=() if ok else (self.payout.amount_reference or "payout_amount",),
                extra_diagnostics=(f"monitoring={self.monitoring.value}",),
                context=context,
            )
        return self._build_cash_digital_result(
            trigger_status=ev.status,
            payout_amount=Decimal("0") if ev.status is TriggerStatus.NOT_TRIGGERED else None,
            mode=mode,
            unresolved=ev.unresolved_keys,
            extra_diagnostics=(f"monitoring={self.monitoring.value}",),
            context=context,
        )

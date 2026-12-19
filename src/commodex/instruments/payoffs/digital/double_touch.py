"""Double-touch digital payoff (EITHER upper/lower barrier hit, or BOTH barriers hit) (Section 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import BoundaryTreatment
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, DigitalPayoutSpec, DigitalSettlementTiming
from .threshold import (
    CompositeThresholdCondition,
    LogicalCombinator,
    MonitoringStyle,
    ThresholdCondition,
    ThresholdDirection,
    TriggerStatus,
    evaluate_composite_threshold,
)

__all__ = (
    "DoubleTouchMode",
    "DoubleTouchPayoff",
)


class DoubleTouchMode(StrEnum):
    """Whether touching EITHER barrier or BOTH upper & lower barriers triggers payout."""

    EITHER = "either"
    BOTH = "both"


@dataclass(frozen=True, kw_only=True)
class DoubleTouchPayoff(BaseDigitalPayoff):
    """Double-touch digital paying when either (or both) of ``lower_barrier`` and ``upper_barrier`` are touched."""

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
    lower_barrier: Decimal
    upper_barrier: Decimal
    touch_mode: DoubleTouchMode = DoubleTouchMode.EITHER
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    monitoring: MonitoringStyle = MonitoringStyle.DISCRETE
    payout: DigitalPayoutSpec
    settlement_timing: DigitalSettlementTiming = DigitalSettlementTiming.IMMEDIATE

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        lo = _exact_decimal(self.lower_barrier, "lower_barrier")
        hi = _exact_decimal(self.upper_barrier, "upper_barrier")
        if hi <= lo:
            raise ValueError(f"upper_barrier ({hi}) must exceed lower_barrier ({lo})")
        object.__setattr__(self, "lower_barrier", lo)
        object.__setattr__(self, "upper_barrier", hi)
        tm = self.touch_mode if isinstance(self.touch_mode, DoubleTouchMode) else DoubleTouchMode(str(self.touch_mode))
        object.__setattr__(self, "touch_mode", tm)
        m = self.monitoring if isinstance(self.monitoring, MonitoringStyle) else MonitoringStyle(str(self.monitoring))
        if m is MonitoringStyle.TERMINAL:
            raise ValueError("DoubleTouchPayoff requires DISCRETE or CONTINUOUS monitoring")
        object.__setattr__(self, "monitoring", m)
        if not isinstance(self.payout, DigitalPayoutSpec):
            raise TypeError("payout must be a DigitalPayoutSpec")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path",
                dependency_kind="observable",
                target_reference=self.path_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        low_cond = ThresholdCondition(
            observable_key=self.path_key,
            level=self.lower_barrier,
            direction=ThresholdDirection.BELOW,
            boundary=self.lower_boundary,
            monitoring=self.monitoring,
        )
        high_cond = ThresholdCondition(
            observable_key=self.path_key,
            level=self.upper_barrier,
            direction=ThresholdDirection.ABOVE,
            boundary=self.upper_boundary,
            monitoring=self.monitoring,
        )
        combinator = LogicalCombinator.OR if self.touch_mode is DoubleTouchMode.EITHER else LogicalCombinator.AND
        ev = evaluate_composite_threshold(
            CompositeThresholdCondition(conditions=(low_cond, high_cond), combinator=combinator),
            context,
        )
        if ev.status is TriggerStatus.TRIGGERED:
            amt, ok = self.payout.resolve(context)
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.TRIGGERED,
                payout_amount=amt if ok else None,
                mode=mode,
                unresolved=() if ok else (self.payout.amount_reference or "payout_amount",),
                extra_diagnostics=(f"touch_mode={self.touch_mode.value}",),
                context=context,
            )
        return self._build_cash_digital_result(
            trigger_status=ev.status,
            payout_amount=Decimal("0") if ev.status is TriggerStatus.NOT_TRIGGERED else None,
            mode=mode,
            unresolved=ev.unresolved_keys,
            extra_diagnostics=(f"touch_mode={self.touch_mode.value}",),
            context=context,
        )

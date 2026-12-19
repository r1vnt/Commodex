"""Double-no-touch digital payoff paying iff neither lower nor upper barrier is touched (Section 10.4)."""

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
    CompositeThresholdCondition,
    LogicalCombinator,
    MonitoringStyle,
    ThresholdCondition,
    ThresholdDirection,
    TriggerStatus,
    evaluate_composite_threshold,
)

__all__ = ("DoubleNoTouchPayoff",)


@dataclass(frozen=True, kw_only=True)
class DoubleNoTouchPayoff(BaseDigitalPayoff):
    """Pays ``payout`` iff price stays strictly/inclusively between ``lower_barrier`` and ``upper_barrier`` throughout."""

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
    lower_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    upper_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    monitoring: MonitoringStyle = MonitoringStyle.DISCRETE
    payout: DigitalPayoutSpec
    settlement_timing: DigitalSettlementTiming = DigitalSettlementTiming.DEFERRED

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        lo = _exact_decimal(self.lower_barrier, "lower_barrier")
        hi = _exact_decimal(self.upper_barrier, "upper_barrier")
        if hi <= lo:
            raise ValueError(f"upper_barrier ({hi}) must exceed lower_barrier ({lo})")
        object.__setattr__(self, "lower_barrier", lo)
        object.__setattr__(self, "upper_barrier", hi)
        m = self.monitoring if isinstance(self.monitoring, MonitoringStyle) else MonitoringStyle(str(self.monitoring))
        if m is MonitoringStyle.TERMINAL:
            raise ValueError("DoubleNoTouchPayoff requires DISCRETE or CONTINUOUS monitoring")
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
        low_breach = ThresholdCondition(
            observable_key=self.path_key,
            level=self.lower_barrier,
            direction=ThresholdDirection.BELOW,
            boundary=self.lower_boundary,
            monitoring=self.monitoring,
        )
        high_breach = ThresholdCondition(
            observable_key=self.path_key,
            level=self.upper_barrier,
            direction=ThresholdDirection.ABOVE,
            boundary=self.upper_boundary,
            monitoring=self.monitoring,
        )
        any_breach = evaluate_composite_threshold(
            CompositeThresholdCondition(conditions=(low_breach, high_breach), combinator=LogicalCombinator.OR),
            context,
        )

        if any_breach.status is TriggerStatus.TRIGGERED:
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.NOT_TRIGGERED,
                payout_amount=Decimal("0"),
                mode=mode,
                extra_diagnostics=("double_no_touch_status=knocked_out",),
                context=context,
            )
        if any_breach.status is TriggerStatus.UNCONFIRMED:
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.UNCONFIRMED,
                payout_amount=None,
                mode=mode,
                unresolved=any_breach.unresolved_keys,
                extra_diagnostics=("double_no_touch_status=monitoring_open",),
                context=context,
            )

        amt, ok = self.payout.resolve(context)
        return self._build_cash_digital_result(
            trigger_status=TriggerStatus.TRIGGERED,
            payout_amount=amt if ok else None,
            mode=mode,
            unresolved=() if ok else (self.payout.amount_reference or "payout_amount",),
            extra_diagnostics=("double_no_touch_status=survived",),
            context=context,
        )

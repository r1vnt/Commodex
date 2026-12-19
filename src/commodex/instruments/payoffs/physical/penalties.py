"""Contractual physical penalties (demurrage, late delivery, off-spec, imbalance) (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import PhysicalSide

__all__ = (
    "PhysicalPenaltyKind",
    "PhysicalPenaltyPayoff",
)


class PhysicalPenaltyKind(StrEnum):
    """Classification of physical contractual penalty or liquidated damages."""

    DEMURRAGE = "demurrage"
    LATE_DELIVERY = "late_delivery"
    OFF_SPEC_QUALITY = "off_spec_quality"
    IMBALANCE = "imbalance"
    DOCUMENTARY = "documentary"
    NOMINATION_BREACH = "nomination_breach"


@dataclass(frozen=True, kw_only=True)
class PhysicalPenaltyPayoff(NonLinearPayoff):
    """Computes capped/floored physical contractual penalty above an allowed tolerance/laytime threshold."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.PHYSICAL,
            PayoffCapability.NON_LINEAR,
            PayoffCapability.SCALAR,
        }
    )

    penalty_kind: PhysicalPenaltyKind
    breach_metric_key: str
    allowance_threshold: Decimal = Decimal("0")  # e.g. allowed laytime hours or imbalance tolerance
    rate_per_breach_unit: Decimal
    currency: str
    payer_is_reporting_party: bool = True  # True => negative cash flow; False => positive cash flow
    penalty_cap: Decimal | None = None
    flat_fee_if_breached: Decimal = Decimal("0")
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        pk = self.penalty_kind if isinstance(self.penalty_kind, PhysicalPenaltyKind) else PhysicalPenaltyKind(str(self.penalty_kind))
        object.__setattr__(self, "penalty_kind", pk)
        object.__setattr__(self, "breach_metric_key", _text(self.breach_metric_key, "breach_metric_key"))
        at = _exact_decimal(self.allowance_threshold, "allowance_threshold")
        if at < Decimal("0"):
            raise ValueError("allowance_threshold must be >= 0")
        object.__setattr__(self, "allowance_threshold", at)
        rt = _exact_decimal(self.rate_per_breach_unit, "rate_per_breach_unit")
        if rt < Decimal("0"):
            raise ValueError("rate_per_breach_unit must be >= 0")
        object.__setattr__(self, "rate_per_breach_unit", rt)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.penalty_cap is not None:
            pc = _exact_decimal(self.penalty_cap, "penalty_cap")
            if pc < Decimal("0"):
                raise ValueError("penalty_cap must be >= 0")
            object.__setattr__(self, "penalty_cap", pc)
        ff = _exact_decimal(self.flat_fee_if_breached, "flat_fee_if_breached")
        if ff < Decimal("0"):
            raise ValueError("flat_fee_if_breached must be >= 0")
        object.__setattr__(self, "flat_fee_if_breached", ff)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.breach_metric_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:breach_metric",
                dependency_kind="observable",
                target_reference=self.breach_metric_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        metric, ok = resolve_linear_input(context, self.breach_metric_key)
        if not ok or metric is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.breach_metric_key,),
            )

        excess = max(metric - self.allowance_threshold, Decimal("0"))
        if excess == Decimal("0"):
            mag = Decimal("0")
        else:
            mag = self.flat_fee_if_breached + excess * self.rate_per_breach_unit
            if self.penalty_cap is not None and mag > self.penalty_cap:
                mag = self.penalty_cap

        sign = Decimal("-1") if self.payer_is_reporting_party else Decimal("1")
        signed = apply_rounding(mag * sign, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"penalty_kind={self.penalty_kind.value}",
                f"breach_excess={format(excess.normalize(), 'f')}",
            ),
        )

"""Quantity-or-nothing digital payoff generating a fixed or variable physical quantity outcome (Section 10.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, resolve_linear_input, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, PhysicalAssetOutcome
from .threshold import ThresholdCondition, TriggerStatus, evaluate_threshold

__all__ = ("QuantityOrNothingPayoff",)


@dataclass(frozen=True, kw_only=True)
class QuantityOrNothingPayoff(BaseDigitalPayoff):
    """Digital physical/volume payoff delivering ``Q * 1_A`` units upon trigger confirmation."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.CONTINGENT,
            PayoffCapability.QUANTITY,
        }
    )

    condition: ThresholdCondition
    commodity_reference: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    quantity_unit: str | None = None
    contract_multiplier: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.condition, ThresholdCondition):
            raise TypeError("condition must be a ThresholdCondition")
        object.__setattr__(self, "commodity_reference", _text(self.commodity_reference, "commodity_reference"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("QuantityOrNothingPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:trigger",
                dependency_kind="observable",
                target_reference=self.condition.observable_key,
            )
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate_outcome(self, context: Any) -> PhysicalAssetOutcome | None:
        ev = evaluate_threshold(self.condition, context)
        if ev.status is TriggerStatus.UNCONFIRMED:
            return None
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            return None
        return PhysicalAssetOutcome(
            triggered=ev.is_triggered,
            commodity_reference=self.commodity_reference,
            quantity=(q_val * self.contract_multiplier) if ev.is_triggered else Decimal("0"),
            quantity_unit=self.quantity_unit,
            settlement_timing=self.settlement_timing,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        ev = evaluate_threshold(self.condition, context)
        if ev.status is TriggerStatus.UNCONFIRMED:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=mode,
                value=None,
                currency=self.currency,
                unit=self.quantity_unit,
                unresolved_requirements=ev.unresolved_keys,
                diagnostics=(f"trigger_status={ev.status.value}",),
            )

        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=mode,
                value=None,
                currency=self.currency,
                unit=self.quantity_unit,
                unresolved_requirements=(self.quantity_reference or "quantity",),
            )

        delivered = (q_val * self.contract_multiplier) if ev.is_triggered else Decimal("0")
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.QUANTITY,
            mode=mode,
            value=None,
            quantity=delivered,
            currency=self.currency,
            unit=self.quantity_unit,
            diagnostics=(
                f"trigger_status={ev.status.value}",
                f"commodity_reference={self.commodity_reference}",
                f"settlement_timing={self.settlement_timing.value}",
            ),
        )

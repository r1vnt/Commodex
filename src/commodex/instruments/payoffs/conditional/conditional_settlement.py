"""Conditional settlement payoff switching settlement modality via 3-valued logic (Section 30.1).

Supports contracts whose settlement outcome depends on a contractual condition, market disruption
event, election state, or price threshold (e.g., physical commodity delivery vs cash settlement,
entitlement transfer vs monetary discharge, or futures position creation vs cash payout).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import ConditionProtocol

__all__ = (
    "ConditionalSettlementOutcome",
    "SettlementBranchSpec",
    "ConditionalSettlementPayoff",
)


class ConditionalSettlementOutcome(StrEnum):
    """Explicit contractual settlement modality selected by a conditional settlement rule."""

    CASH = "cash"
    PHYSICAL_DELIVERY = "physical_delivery"
    ENTITLEMENT_TRANSFER = "entitlement_transfer"
    POSITION_CREATION = "position_creation"
    SERVICE = "service"
    NO_OBLIGATION = "no_obligation"

    def to_payoff_outcome_type(self) -> PayoffOutcomeType:
        mapping = {
            ConditionalSettlementOutcome.CASH: PayoffOutcomeType.CASH,
            ConditionalSettlementOutcome.PHYSICAL_DELIVERY: PayoffOutcomeType.QUANTITY,
            ConditionalSettlementOutcome.ENTITLEMENT_TRANSFER: PayoffOutcomeType.ENTITLEMENT,
            ConditionalSettlementOutcome.POSITION_CREATION: PayoffOutcomeType.POSITION_CREATION,
            ConditionalSettlementOutcome.SERVICE: PayoffOutcomeType.SERVICE,
            ConditionalSettlementOutcome.NO_OBLIGATION: PayoffOutcomeType.CASH,
        }
        return mapping[self]


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementBranchSpec:
    """Contractual specification of one settlement outcome branch (cash, physical, entitlement, etc.)."""

    branch_id: str
    settlement_outcome: ConditionalSettlementOutcome
    payoff: BasePayoff | None = None
    fixed_amount: Decimal | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    currency: str | None = None
    settlement_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _text(self.branch_id, "branch_id"))
        so = (
            self.settlement_outcome
            if isinstance(self.settlement_outcome, ConditionalSettlementOutcome)
            else ConditionalSettlementOutcome(str(self.settlement_outcome))
        )
        object.__setattr__(self, "settlement_outcome", so)
        if self.payoff is not None and not isinstance(self.payoff, BasePayoff):
            raise TypeError("SettlementBranchSpec.payoff must be a BasePayoff or None")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"SettlementBranchSpec.quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)
        if self.quantity_unit is not None:
            object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.currency is not None:
            object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.settlement_reference is not None:
            object.__setattr__(self, "settlement_reference", _text(self.settlement_reference, "settlement_reference"))


@dataclass(frozen=True, kw_only=True)
class ConditionalSettlementPayoff(NonLinearPayoff):
    """Selects between two :class:`SettlementBranchSpec` modalities using 3-valued Kleene logic."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    condition: ConditionProtocol
    currency: str
    if_true_settlement: SettlementBranchSpec
    if_false_settlement: SettlementBranchSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if not isinstance(self.if_true_settlement, SettlementBranchSpec):
            raise TypeError("if_true_settlement must be a SettlementBranchSpec")
        if not isinstance(self.if_false_settlement, SettlementBranchSpec):
            raise TypeError("if_false_settlement must be a SettlementBranchSpec")

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = list(self.condition.get_required_keys())
        for spec in (self.if_true_settlement, self.if_false_settlement):
            if spec.payoff is not None:
                refs.extend(spec.payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cond:{k}",
                dependency_kind="condition_input",
                target_reference=k,
            )
            for k in self.condition.get_required_keys()
        ]
        for spec in (self.if_true_settlement, self.if_false_settlement):
            if spec.payoff is not None:
                deps.extend(spec.payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ce = self.condition.evaluate_condition(context)
        if ce.is_unknown:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=ce.unresolved_keys,
                diagnostics=("truth_value=unknown", ce.detail),
            )

        branch_label = "true" if ce.is_true else "false"
        spec = self.if_true_settlement if ce.is_true else self.if_false_settlement
        outcome_type = spec.settlement_outcome.to_payoff_outcome_type()
        diag_base = [
            f"branch={branch_label}",
            f"settlement_branch={spec.branch_id}",
            f"settlement_outcome={spec.settlement_outcome.value}",
        ]
        if spec.settlement_reference is not None:
            diag_base.append(f"settlement_reference={spec.settlement_reference}")
        diag_base.append(ce.detail)

        if spec.settlement_outcome is ConditionalSettlementOutcome.NO_OBLIGATION:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=Decimal("0"),
                currency=spec.currency or self.currency,
                unit=spec.currency or self.currency,
                diagnostics=tuple(diag_base),
            )

        if spec.payoff is not None:
            res = spec.payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=res.status,
                outcome_type=outcome_type,
                mode=eval_mode,
                value=res.value,
                quantity=res.quantity if res.quantity is not None else spec.quantity,
                currency=res.currency or spec.currency or self.currency,
                unit=spec.quantity_unit or res.unit or spec.currency or self.currency,
                unresolved_requirements=res.unresolved_requirements,
                component_results=(res,),
                diagnostics=tuple(diag_base),
            )

        val = spec.fixed_amount if spec.fixed_amount is not None else spec.quantity
        if val is None:
            val = Decimal("0")
        ccy = spec.currency or self.currency
        unit = spec.quantity_unit if outcome_type is not PayoffOutcomeType.CASH and spec.quantity_unit else ccy
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome_type,
            mode=eval_mode,
            value=val,
            quantity=spec.quantity,
            currency=ccy if outcome_type is PayoffOutcomeType.CASH else spec.currency,
            unit=unit,
            diagnostics=tuple(diag_base),
        )

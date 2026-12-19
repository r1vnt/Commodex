"""Conditional quantity payoff selecting volume (and optional monetisation) via 3-valued logic (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import ConditionProtocol, resolve_numeric_value

__all__ = ("ConditionalQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConditionalQuantityPayoff(NonLinearPayoff):
    """Selects contractual quantity based on a 3-valued condition (e.g. accumulator doubling or force majeure).

    - If ``unit_price_key`` or ``unit_price`` is supplied, monetises ``selected_quantity * unit_price``
      (returning ``PayoffOutcomeType.CASH`` with ``quantity=selected_quantity``).
    - Otherwise returns ``PayoffOutcomeType.QUANTITY`` with ``value=selected_quantity``.
    - Short-circuits so only the selected branch's quantity key is resolved; propagates ``UNKNOWN``
      without selecting the false branch.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.QUANTITY,
        }
    )

    condition: ConditionProtocol
    quantity_unit: str
    if_true_quantity: Decimal | None = None
    if_true_quantity_key: str | None = None
    if_false_quantity: Decimal | None = None
    if_false_quantity_key: str | None = None
    currency: str | None = None
    unit_price_key: str | None = None
    unit_price: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.if_true_quantity is None and self.if_true_quantity_key is None:
            raise ValueError("ConditionalQuantityPayoff requires if_true_quantity or if_true_quantity_key")
        if self.if_false_quantity is None and self.if_false_quantity_key is None:
            raise ValueError("ConditionalQuantityPayoff requires if_false_quantity or if_false_quantity_key")
        if self.if_true_quantity is not None:
            qt = _exact_decimal(self.if_true_quantity, "if_true_quantity")
            if qt < Decimal("0"):
                raise ValueError(f"if_true_quantity must be >= 0 (got {qt})")
            object.__setattr__(self, "if_true_quantity", qt)
        if self.if_false_quantity is not None:
            qf = _exact_decimal(self.if_false_quantity, "if_false_quantity")
            if qf < Decimal("0"):
                raise ValueError(f"if_false_quantity must be >= 0 (got {qf})")
            object.__setattr__(self, "if_false_quantity", qf)
        if self.if_true_quantity_key is not None:
            object.__setattr__(self, "if_true_quantity_key", _text(self.if_true_quantity_key, "if_true_quantity_key"))
        if self.if_false_quantity_key is not None:
            object.__setattr__(self, "if_false_quantity_key", _text(self.if_false_quantity_key, "if_false_quantity_key"))
        if self.unit_price_key is not None:
            object.__setattr__(self, "unit_price_key", _text(self.unit_price_key, "unit_price_key"))
        if self.unit_price is not None:
            object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))
        if self.currency is not None:
            object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if (self.unit_price_key is not None or self.unit_price is not None) and self.currency is None:
            raise ValueError("currency is required when unit_price or unit_price_key is specified")

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = list(self.condition.get_required_keys())
        for k in (self.if_true_quantity_key, self.if_false_quantity_key, self.unit_price_key):
            if k is not None:
                refs.append(k)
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
        for label, key in (
            ("true_qty", self.if_true_quantity_key),
            ("false_qty", self.if_false_quantity_key),
            ("unit_price", self.unit_price_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{label}",
                        dependency_kind="observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        is_cash = self.unit_price_key is not None or self.unit_price is not None
        outcome = PayoffOutcomeType.CASH if is_cash else PayoffOutcomeType.QUANTITY

        ce = self.condition.evaluate_condition(context)
        if ce.is_unknown:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=outcome,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unit=self.currency if is_cash else self.quantity_unit,
                unresolved_requirements=ce.unresolved_keys,
                diagnostics=("truth_value=unknown", ce.detail),
            )

        if ce.is_true:
            branch = "true"
            q_key, q_static = self.if_true_quantity_key, self.if_true_quantity
        else:
            branch = "false"
            q_key, q_static = self.if_false_quantity_key, self.if_false_quantity

        qty, ok_q = resolve_numeric_value(
            context,
            q_key,
            static_value=None if q_key is not None else q_static,
        )
        if not ok_q or qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=outcome,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unit=self.currency if is_cash else self.quantity_unit,
                unresolved_requirements=(q_key or f"{branch}_quantity",),
                diagnostics=(f"branch={branch}", "missing_selected_quantity"),
            )
        if qty < Decimal("0"):
            raise ValueError(f"Resolved conditional quantity must be >= 0 (got {qty})")

        if not is_cash:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=qty,
                quantity=qty,
                unit=self.quantity_unit,
                diagnostics=(f"branch={branch}", ce.detail),
            )

        price, ok_p = resolve_numeric_value(
            context,
            self.unit_price_key,
            static_value=None if self.unit_price_key is not None else self.unit_price,
        )
        if not ok_p or price is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                quantity=qty,
                currency=self.currency,
                unit=self.currency,
                unresolved_requirements=(self.unit_price_key or "unit_price",),
                diagnostics=(f"branch={branch}", f"resolved_quantity={qty}"),
            )

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=qty * price,
            quantity=qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"branch={branch}", f"quantity={qty}", f"unit_price={price}", ce.detail),
        )

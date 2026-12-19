"""Conditional currency payoff switching payout currency & FX conversion via 3-valued logic (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import ConditionProtocol, resolve_numeric_value

__all__ = ("ConditionalCurrencyPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConditionalCurrencyPayoff(NonLinearPayoff):
    """Determines payout currency (and optional conversion FX rate) conditionally via 3-valued logic.

    Example: dual-currency commodity settlement paying in ``USD`` normally, or converting into
    ``EUR`` at an agreed conversion rate if an FX or disruption trigger is satisfied.

    Short-circuits so only the selected branch's FX key is resolved; propagates ``UNKNOWN``
    without falling back to the false currency.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    condition: ConditionProtocol
    base_currency: str
    if_true_currency: str
    if_false_currency: str
    base_payoff: BasePayoff | None = None
    base_amount: Decimal | None = None
    if_true_fx_rate: Decimal | None = None
    if_true_fx_key: str | None = None
    if_false_fx_rate: Decimal | None = None
    if_false_fx_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        bc = _normalize_ccy(self.base_currency, "base_currency")
        tc = _normalize_ccy(self.if_true_currency, "if_true_currency")
        fc = _normalize_ccy(self.if_false_currency, "if_false_currency")
        object.__setattr__(self, "base_currency", bc)
        object.__setattr__(self, "if_true_currency", tc)
        object.__setattr__(self, "if_false_currency", fc)

        if self.base_payoff is None and self.base_amount is None:
            raise ValueError("ConditionalCurrencyPayoff requires either base_payoff or base_amount")
        if self.base_payoff is not None and not isinstance(self.base_payoff, BasePayoff):
            raise TypeError("base_payoff must be a BasePayoff or None")
        if self.base_amount is not None:
            object.__setattr__(self, "base_amount", _exact_decimal(self.base_amount, "base_amount"))

        for rate_attr, key_attr, target_ccy in (
            ("if_true_fx_rate", "if_true_fx_key", tc),
            ("if_false_fx_rate", "if_false_fx_key", fc),
        ):
            rate_val = getattr(self, rate_attr)
            key_val = getattr(self, key_attr)
            if rate_val is not None:
                dec = _exact_decimal(rate_val, rate_attr)
                if dec <= Decimal("0"):
                    raise ValueError(f"{rate_attr} must be > 0 (got {dec})")
                object.__setattr__(self, rate_attr, dec)
            if key_val is not None:
                object.__setattr__(self, key_attr, _text(key_val, key_attr))
            if target_ccy != bc and rate_val is None and key_val is None:
                raise ValueError(
                    f"Target currency {target_ccy} differs from base_currency {bc} and requires "
                    f"{rate_attr} or {key_attr}"
                )

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = list(self.condition.get_required_keys())
        if self.base_payoff is not None:
            refs.extend(self.base_payoff.get_underlying_references())
        for k in (self.if_true_fx_key, self.if_false_fx_key):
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
        if self.base_payoff is not None:
            deps.extend(self.base_payoff.get_dependencies())
        for label, key in (("true_fx", self.if_true_fx_key), ("false_fx", self.if_false_fx_key)):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{label}",
                        dependency_kind="fx",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ce = self.condition.evaluate_condition(context)
        if ce.is_unknown:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.base_currency,
                unresolved_requirements=ce.unresolved_keys,
                diagnostics=("truth_value=unknown", ce.detail),
            )

        if ce.is_true:
            branch = "true"
            target_ccy = self.if_true_currency
            fx_key, fx_static = self.if_true_fx_key, self.if_true_fx_rate
        else:
            branch = "false"
            target_ccy = self.if_false_currency
            fx_key, fx_static = self.if_false_fx_key, self.if_false_fx_rate

        comp_results: tuple[PayoffResult, ...] = ()
        if self.base_payoff is not None:
            base_res = self.base_payoff.evaluate(context)
            comp_results = (base_res,)
            if base_res.status is not EvaluationStatus.COMPLETE or base_res.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=base_res.status,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=target_ccy,
                    unresolved_requirements=base_res.unresolved_requirements,
                    component_results=comp_results,
                    diagnostics=(f"branch={branch}", f"selected_currency={target_ccy}"),
                )
            base_val = base_res.value
        else:
            assert self.base_amount is not None
            base_val = self.base_amount

        if target_ccy == self.base_currency and fx_key is None and fx_static is None:
            fx_rate = Decimal("1")
        else:
            resolved_fx, ok_fx = resolve_numeric_value(
                context,
                fx_key,
                static_value=None if fx_key is not None else fx_static,
            )
            if not ok_fx or resolved_fx is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=target_ccy,
                    unresolved_requirements=(fx_key or f"{branch}_fx_rate",),
                    component_results=comp_results,
                    diagnostics=(f"branch={branch}", f"selected_currency={target_ccy}", "missing_fx"),
                )
            if resolved_fx <= Decimal("0"):
                raise ValueError(f"Resolved FX rate must be > 0 (got {resolved_fx})")
            fx_rate = resolved_fx

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=base_val * fx_rate,
            currency=target_ccy,
            unit=target_ccy,
            component_results=comp_results,
            diagnostics=(
                f"branch={branch}",
                f"selected_currency={target_ccy}",
                f"fx_rate={fx_rate}",
                ce.detail,
            ),
        )

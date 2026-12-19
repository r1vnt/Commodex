"""Periodic fixed-floating freight swap payoff across multiple settlement periods (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..averaging.arithmetic import compute_arithmetic_average
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff

__all__ = (
    "FreightSwapPeriodSpec",
    "FreightSwapPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightSwapPeriodSpec:
    """Single contractual settlement period inside a multi-period freight swap."""

    period_id: str
    fixed_rate: Decimal
    quantity: Decimal | None = None
    quantity_key: str | None = None
    reference_rate_key: str | None = None
    route_rate_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "fixed_rate", _exact_decimal(self.fixed_rate, "fixed_rate"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError("period quantity must be >= 0")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.quantity is None and self.quantity_key is None:
            raise ValueError(f"FreightSwapPeriodSpec {self.period_id!r} requires quantity or quantity_key")
        if self.reference_rate_key is not None:
            object.__setattr__(self, "reference_rate_key", _text(self.reference_rate_key, "reference_rate_key"))
        rks = tuple(_text(k, "route_rate_key") for k in self.route_rate_keys)
        object.__setattr__(self, "route_rate_keys", rks)
        if self.reference_rate_key is None and not rks:
            raise ValueError(f"FreightSwapPeriodSpec {self.period_id!r} requires reference_rate_key or route_rate_keys")


@dataclass(frozen=True, kw_only=True)
class FreightSwapPayoff(BaseFreightPayoff):
    """Multi-period fixed-floating freight swap ``sum_p Q_p * (R_bar_p - K_p)``."""

    periods: tuple[FreightSwapPeriodSpec, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("FreightSwapPayoff requires at least one FreightSwapPeriodSpec")
        for p in ps:
            if not isinstance(p, FreightSwapPeriodSpec):
                raise TypeError("periods must contain FreightSwapPeriodSpec instances")
        object.__setattr__(self, "periods", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for p in self.periods:
            if p.route_rate_keys:
                refs.extend(p.route_rate_keys)
            elif p.reference_rate_key is not None:
                refs.append(p.reference_rate_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rate:{ref}",
                dependency_kind="observable",
                target_reference=ref,
            )
            for ref in self.get_underlying_references()
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        total = Decimal("0")
        total_qty = Decimal("0")
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        realised = 0

        for p in self.periods:
            p_miss: list[str] = []
            r_bar: Decimal | None = None
            if p.route_rate_keys:
                vals: list[Decimal] = []
                for k in p.route_rate_keys:
                    v, ok = resolve_linear_input(context, k)
                    if ok and v is not None:
                        vals.append(v)
                    else:
                        p_miss.append(k)
                if not p_miss:
                    r_bar = compute_arithmetic_average(vals).value
            else:
                v, ok = resolve_linear_input(context, p.reference_rate_key)
                if ok and v is not None:
                    r_bar = v
                else:
                    p_miss.append(p.reference_rate_key or f"{p.period_id}:rate")

            q, ok_q = resolve_linear_input(
                context,
                p.quantity_key,
                static_value=None if p.quantity_key is not None else p.quantity,
                is_parameter=True,
            )
            if not ok_q or q is None:
                p_miss.append(p.quantity_key or f"{p.period_id}:quantity")

            if p_miss or r_bar is None or q is None:
                unresolved.extend(p_miss)
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{p.period_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=tuple(p_miss),
                    )
                )
                continue

            pval = q * (r_bar - p.fixed_rate)
            total += pval
            total_qty += q
            realised += 1
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=pval,
                    quantity=q,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        if unresolved:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
            )

        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(f"settled_periods={len(self.periods)}",),
        )

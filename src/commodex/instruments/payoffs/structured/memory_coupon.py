"""Memory (Phoenix/Snowball) coupon payoff retaining unpaid coupons until barrier recovery (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseStructuredPayoff, extract_state_as_of, resolve_structured_value
from .contingent_coupon import ContingentCouponPeriod

__all__ = ("MemoryCouponPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class MemoryCouponPayoff(BaseStructuredPayoff):
    """Retains missed contingent coupons in memory and pays them in full upon the next qualifying period."""

    periods: tuple[ContingentCouponPeriod, ...]
    barrier_inclusive: bool = True
    prior_unpaid_memory: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("MemoryCouponPayoff requires at least one ContingentCouponPeriod")
        for p in ps:
            if not isinstance(p, ContingentCouponPeriod):
                raise TypeError("periods must contain ContingentCouponPeriod instances")
        object.__setattr__(self, "periods", ps)
        pum = _exact_decimal(self.prior_unpaid_memory, "prior_unpaid_memory")
        if pum < _ZERO:
            raise ValueError("prior_unpaid_memory must be >= 0")
        object.__setattr__(self, "prior_unpaid_memory", pum)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.observation_key for p in self.periods))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:{p.period_id}",
                dependency_kind="observable",
                target_reference=p.observation_key,
            )
            for p in self.periods
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        memory_bal = self.prior_unpaid_memory
        total_paid = _ZERO
        comp_results: list[PayoffResult] = []
        missing: list[str] = []
        realised = 0

        for p in self.periods:
            val, ok = resolve_structured_value(context, p.observation_key)
            if not ok or val is None:
                missing.append(p.observation_key)
                continue
            realised += 1
            if p.pay_when_above:
                hit = (val >= p.coupon_barrier) if self.barrier_inclusive else (val > p.coupon_barrier)
            else:
                hit = (val <= p.coupon_barrier) if self.barrier_inclusive else (val < p.coupon_barrier)
            period_base = self.notional * p.coupon_rate
            if hit:
                paid = period_base + memory_bal
                memory_bal = _ZERO
            else:
                paid = _ZERO
                memory_bal += period_base
            total_paid += paid
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=paid,
                    currency=self.currency,
                    unit=self.currency,
                )
            )

        st = PayoffState(
            state_id=f"{self.payoff_id}:memory_state",
            as_of=extract_state_as_of(context),
            values={"unpaid_memory_balance": memory_bal, "total_paid_coupons": total_paid},
        )
        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
                component_results=tuple(comp_results),
                resulting_state=st,
            )

        signed = apply_rounding(
            total_paid * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            resulting_state=st,
            diagnostics=(f"remaining_unpaid_memory={format(memory_bal.normalize(), 'f')}",),
        )

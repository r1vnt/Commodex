"""Contingent coupon payoff paying scheduled coupons only when barrier conditions are met (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = (
    "ContingentCouponPeriod",
    "ContingentCouponPayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContingentCouponPeriod:
    """Single periodic contingent coupon observation."""

    period_id: str
    observation_key: str
    coupon_barrier: Decimal
    coupon_rate: Decimal
    pay_when_above: bool = True  # True: S_t >= barrier; False: S_t <= barrier

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "observation_key", _text(self.observation_key, "observation_key"))
        object.__setattr__(self, "coupon_barrier", _exact_decimal(self.coupon_barrier, "coupon_barrier"))
        cr = _exact_decimal(self.coupon_rate, "coupon_rate")
        if cr < _ZERO:
            raise ValueError("coupon_rate must be >= 0")
        object.__setattr__(self, "coupon_rate", cr)


@dataclass(frozen=True, kw_only=True)
class ContingentCouponPayoff(BaseStructuredPayoff):
    """Pays ``notional * coupon_rate`` on each scheduled period where the coupon barrier is satisfied."""

    periods: tuple[ContingentCouponPeriod, ...]
    barrier_inclusive: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("ContingentCouponPayoff requires at least one ContingentCouponPeriod")
        for p in ps:
            if not isinstance(p, ContingentCouponPeriod):
                raise TypeError("periods must contain ContingentCouponPeriod instances")
        object.__setattr__(self, "periods", ps)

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
        total = _ZERO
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
            amt = (self.notional * p.coupon_rate) if hit else _ZERO
            total += amt
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=amt,
                    currency=self.currency,
                    unit=self.currency,
                )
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
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
        )

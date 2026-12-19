"""Multi-period aggregate limit and aggregate deductible tracking for insurance/parametric contracts (Section 27)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseInsurancePayoff

__all__ = (
    "AggregateLimitEvaluation",
    "apply_aggregate_limit",
    "AggregateLimitPayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregateLimitEvaluation:
    """Per-period and cumulative aggregate limit/deductible accounting across multiple observation periods."""

    period_payouts: tuple[Decimal, ...]
    total_payout: Decimal
    remaining_aggregate_limit: Decimal
    remaining_aggregate_deductible: Decimal


def apply_aggregate_limit(
    period_raw_payouts: Sequence[Decimal],
    *,
    aggregate_limit: Decimal,
    aggregate_deductible: Decimal = _ZERO,
    prior_paid: Decimal = _ZERO,
    prior_absorbed_deductible: Decimal = _ZERO,
) -> AggregateLimitEvaluation:
    """Apply shared aggregate deductible and aggregate limit sequentially across observation periods."""
    agg_lim = _exact_decimal(aggregate_limit, "aggregate_limit")
    agg_ded = _exact_decimal(aggregate_deductible, "aggregate_deductible")
    pp = _exact_decimal(prior_paid, "prior_paid")
    pad = _exact_decimal(prior_absorbed_deductible, "prior_absorbed_deductible")
    if agg_lim < _ZERO or agg_ded < _ZERO or pp < _ZERO or pad < _ZERO:
        raise ValueError("Aggregate limit, deductible, and prior totals must be >= 0")

    rem_ded = max(agg_ded - pad, _ZERO)
    rem_lim = max(agg_lim - pp, _ZERO)
    out: list[Decimal] = []
    total = _ZERO

    for raw in period_raw_payouts:
        val = max(_exact_decimal(raw, "period_payout"), _ZERO)
        # First erode any remaining aggregate deductible
        if rem_ded > _ZERO:
            absorbed = min(val, rem_ded)
            rem_ded -= absorbed
            val -= absorbed
        # Then cap by remaining aggregate limit
        paid = min(val, rem_lim)
        rem_lim -= paid
        out.append(paid)
        total += paid

    return AggregateLimitEvaluation(
        period_payouts=tuple(out),
        total_payout=total,
        remaining_aggregate_limit=rem_lim,
        remaining_aggregate_deductible=rem_ded,
    )


@dataclass(frozen=True, kw_only=True)
class AggregateLimitPayoff(BaseInsurancePayoff):
    """Enforces a shared aggregate limit (and optional aggregate deductible) across one or more observation periods."""

    aggregate_limit: Decimal
    aggregate_deductible: Decimal = _ZERO
    period_payoffs: tuple[BaseInsurancePayoff, ...] = ()
    underlying_payoff: BaseInsurancePayoff | None = None
    prior_paid_key: str | None = None
    prior_paid_amount: Decimal = _ZERO
    prior_absorbed_deductible_key: str | None = None
    prior_absorbed_deductible: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        al = _exact_decimal(self.aggregate_limit, "aggregate_limit")
        ad = _exact_decimal(self.aggregate_deductible, "aggregate_deductible")
        pp = _exact_decimal(self.prior_paid_amount, "prior_paid_amount")
        pad = _exact_decimal(self.prior_absorbed_deductible, "prior_absorbed_deductible")
        if al < _ZERO or ad < _ZERO or pp < _ZERO or pad < _ZERO:
            raise ValueError("Aggregate limit/deductible parameters must be >= 0")
        object.__setattr__(self, "aggregate_limit", al)
        object.__setattr__(self, "aggregate_deductible", ad)
        object.__setattr__(self, "prior_paid_amount", pp)
        object.__setattr__(self, "prior_absorbed_deductible", pad)
        if self.prior_paid_key is not None:
            object.__setattr__(self, "prior_paid_key", _text(self.prior_paid_key, "prior_paid_key"))
        if self.prior_absorbed_deductible_key is not None:
            object.__setattr__(
                self, "prior_absorbed_deductible_key", _text(self.prior_absorbed_deductible_key, "prior_absorbed_deductible_key")
            )
        ps = tuple(self.period_payoffs)
        if not ps and self.underlying_payoff is not None:
            ps = (self.underlying_payoff,)
        if not ps:
            raise ValueError("AggregateLimitPayoff requires period_payoffs or underlying_payoff")
        for p in ps:
            if not isinstance(p, BaseInsurancePayoff):
                raise TypeError("All period_payoffs must be BaseInsurancePayoff instances")
            if p.currency != self.currency:
                raise ValueError("All period_payoffs currencies must match AggregateLimitPayoff currency")
        object.__setattr__(self, "period_payoffs", ps)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for p in self.period_payoffs:
            deps.extend(p.get_dependencies())
        if self.prior_paid_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:prior_paid",
                    dependency_kind="state_input",
                    target_reference=self.prior_paid_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pp, ok_pp = resolve_linear_input(
            context,
            self.prior_paid_key,
            static_value=None if self.prior_paid_key is not None else self.prior_paid_amount,
            is_parameter=True,
        )
        pad, ok_pad = resolve_linear_input(
            context,
            self.prior_absorbed_deductible_key,
            static_value=None if self.prior_absorbed_deductible_key is not None else self.prior_absorbed_deductible,
            is_parameter=True,
        )
        missing: list[str] = [
            *([] if (ok_pp and pp is not None) else [self.prior_paid_key or "prior_paid"]),
            *([] if (ok_pad and pad is not None) else [self.prior_absorbed_deductible_key or "prior_absorbed_deductible"]),
        ]

        comp_results: list[PayoffResult] = []
        raw_vals: list[Decimal] = []
        realised = 0
        for p in self.period_payoffs:
            r = p.evaluate(context)
            comp_results.append(r)
            if r.status is EvaluationStatus.COMPLETE and r.value is not None:
                raw_vals.append(r.value)
                realised += 1
            else:
                missing.extend(r.unresolved_requirements)

        if missing or pp is None or pad is None:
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

        ev = apply_aggregate_limit(
            raw_vals,
            aggregate_limit=self.aggregate_limit,
            aggregate_deductible=self.aggregate_deductible,
            prior_paid=pp,
            prior_absorbed_deductible=pad,
        )
        signed = apply_rounding(
            ev.total_payout * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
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
            diagnostics=(
                f"remaining_aggregate_limit={format(ev.remaining_aggregate_limit.normalize(), 'f')}",
                f"remaining_aggregate_deductible={format(ev.remaining_aggregate_deductible.normalize(), 'f')}",
            ),
        )

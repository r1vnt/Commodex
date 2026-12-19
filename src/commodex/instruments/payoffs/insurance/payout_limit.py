"""Per-occurrence contractual payout limit ``min(L_max, payout)`` (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseInsurancePayoff

__all__ = (
    "PayoutLimitSpec",
    "apply_payout_limit",
    "PayoutLimitPayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoutLimitSpec:
    """Contractual per-occurrence limit and optional sublimit."""

    per_occurrence_limit: Decimal
    sublimit: Decimal | None = None

    def __post_init__(self) -> None:
        lim = _exact_decimal(self.per_occurrence_limit, "per_occurrence_limit")
        if lim < _ZERO:
            raise ValueError("per_occurrence_limit must be >= 0")
        object.__setattr__(self, "per_occurrence_limit", lim)
        if self.sublimit is not None:
            sl = _exact_decimal(self.sublimit, "sublimit")
            if sl < _ZERO or sl > lim:
                raise ValueError("sublimit must lie in [0, per_occurrence_limit]")
            object.__setattr__(self, "sublimit", sl)

    @property
    def effective_limit(self) -> Decimal:
        return self.sublimit if self.sublimit is not None else self.per_occurrence_limit


def apply_payout_limit(amount: Decimal, limit: Decimal | PayoutLimitSpec | None) -> Decimal:
    """Cap a non-negative payout at ``L_max``."""
    v = max(_exact_decimal(amount, "amount"), _ZERO)
    if limit is None:
        return v
    lim = limit.effective_limit if isinstance(limit, PayoutLimitSpec) else _exact_decimal(limit, "payout_limit")
    if lim < _ZERO:
        raise ValueError("payout_limit must be >= 0")
    return min(v, lim)


@dataclass(frozen=True, kw_only=True)
class PayoutLimitPayoff(BaseInsurancePayoff):
    """Wraps an underlying insurance payoff with an explicit per-occurrence limit ``L_max``."""

    underlying_payoff: BaseInsurancePayoff
    limit_spec: PayoutLimitSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.underlying_payoff, BaseInsurancePayoff):
            raise TypeError("underlying_payoff must be a BaseInsurancePayoff")
        if not isinstance(self.limit_spec, PayoutLimitSpec):
            raise TypeError("limit_spec must be a PayoutLimitSpec")
        if self.underlying_payoff.currency != self.currency:
            raise ValueError("PayoutLimitPayoff currency must match underlying_payoff currency")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return self.underlying_payoff.get_dependencies()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        inner = self.underlying_payoff.evaluate(context)
        if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner.status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner.unresolved_requirements,
                component_results=(inner,),
            )
        capped = apply_payout_limit(inner.value, self.limit_spec)
        signed = apply_rounding(
            capped * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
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
            component_results=(inner,),
            diagnostics=(
                f"uncapped_payout={format(inner.value.normalize(), 'f')}",
                f"effective_limit={format(self.limit_spec.effective_limit.normalize(), 'f')}",
            ),
        )

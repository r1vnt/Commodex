"""Structured range accrual coupon payoff ``N * coupon_rate * (n_in_range / n_total)`` (Section 28.1)."""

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

__all__ = ("StructuredRangeAccrualPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class StructuredRangeAccrualPayoff(BaseStructuredPayoff):
    """Accrues coupon proportionally to the fraction of observations inside ``[lower_bound, upper_bound]``."""

    observation_keys: tuple[str, ...]
    lower_bound: Decimal
    upper_bound: Decimal
    coupon_rate: Decimal  # Coupon rate for 100% accrual (fraction of notional)
    include_lower: bool = True
    include_upper: bool = True
    accrual_fraction: Decimal = Decimal("1")  # Optional day-count accrual factor alpha
    base_coupon_rate: Decimal = _ZERO  # Unconditional base coupon rate

    def __post_init__(self) -> None:
        super().__post_init__()
        oks = tuple(_text(k, "observation_key") for k in self.observation_keys)
        if not oks:
            raise ValueError("StructuredRangeAccrualPayoff requires at least one observation_key")
        object.__setattr__(self, "observation_keys", oks)
        lo = _exact_decimal(self.lower_bound, "lower_bound")
        hi = _exact_decimal(self.upper_bound, "upper_bound")
        if lo > hi:
            raise ValueError(f"lower_bound ({lo}) cannot exceed upper_bound ({hi})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)
        for attr in ("coupon_rate", "accrual_fraction", "base_coupon_rate"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.observation_keys))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:obs:{k}",
                dependency_kind="observable",
                target_reference=k,
            )
            for k in self.observation_keys
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        in_range = 0
        resolved = 0
        missing: list[str] = []

        for k in self.observation_keys:
            v, ok = resolve_structured_value(context, k)
            if not ok or v is None:
                missing.append(k)
                continue
            resolved += 1
            lo_ok = v >= self.lower_bound if self.include_lower else v > self.lower_bound
            hi_ok = v <= self.upper_bound if self.include_upper else v < self.upper_bound
            if lo_ok and hi_ok:
                in_range += 1

        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if resolved > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        ratio = Decimal(in_range) / Decimal(len(self.observation_keys))
        eff_rate = self.base_coupon_rate + self.coupon_rate * ratio
        amt = self.notional * eff_rate * self.accrual_fraction
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=Decimal(in_range),
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"in_range_count={in_range}/{len(self.observation_keys)}",
                f"accrual_ratio={format(ratio.normalize(), 'f')}",
            ),
        )

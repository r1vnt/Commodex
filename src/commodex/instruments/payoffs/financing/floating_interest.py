"""Floating-rate interest accrual ``I = P * clamp(r + spread, floor, cap) * alpha`` (Section 26.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff, resolve_accrual_fraction, resolve_rate_decimal
from .fixed_interest import compute_simple_interest

__all__ = ("FloatingInterestPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class FloatingInterestPayoff(BaseFinancingPayoff):
    """Floating-rate interest accrual supporting RateObservation fixings, spread, floor, and cap."""

    reference_rate_key: str
    spread: Decimal = _ZERO  # Decimal spread (e.g. 0.025 = +250 bps)
    rate_floor: Decimal | None = None
    rate_cap: Decimal | None = None
    principal: Decimal | None = None
    principal_key: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "reference_rate_key", _text(self.reference_rate_key, "reference_rate_key"))
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))
        fl = _exact_decimal(self.rate_floor, "rate_floor") if self.rate_floor is not None else None
        cap = _exact_decimal(self.rate_cap, "rate_cap") if self.rate_cap is not None else None
        if fl is not None and cap is not None and fl > cap:
            raise ValueError(f"rate_floor ({fl}) cannot exceed rate_cap ({cap})")
        object.__setattr__(self, "rate_floor", fl)
        object.__setattr__(self, "rate_cap", cap)
        if self.principal is not None:
            p = _exact_decimal(self.principal, "principal")
            if p < _ZERO:
                raise ValueError("principal must be >= 0")
            object.__setattr__(self, "principal", p)
        if self.principal_key is not None:
            object.__setattr__(self, "principal_key", _text(self.principal_key, "principal_key"))
        if self.principal is None and self.principal_key is None:
            raise ValueError("FloatingInterestPayoff requires principal or principal_key")
        resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.reference_rate_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rate",
                dependency_kind="rate_observable",
                target_reference=self.reference_rate_key,
            )
        ]
        if self.principal_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:principal",
                    dependency_kind="financing_input",
                    target_reference=self.principal_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        r_ref, ok_r = resolve_rate_decimal(context, self.reference_rate_key)
        p, ok_p = resolve_linear_input(
            context,
            self.principal_key,
            static_value=None if self.principal_key is not None else self.principal,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_r and r_ref is not None) else [self.reference_rate_key]),
            *([] if (ok_p and p is not None) else [self.principal_key or "principal"]),
        ]
        if missing or r_ref is None or p is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        all_in = r_ref + self.spread
        if self.rate_floor is not None and all_in < self.rate_floor:
            all_in = self.rate_floor
        if self.rate_cap is not None and all_in > self.rate_cap:
            all_in = self.rate_cap

        alpha = resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )
        interest = compute_simple_interest(p, all_in, alpha)
        signed = apply_rounding(
            interest * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=p * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"day_count={self.day_count_convention}",
                f"accrual_fraction={format(alpha.normalize(), 'f')}",
                f"all_in_rate={format(all_in.normalize(), 'f')}",
            ),
        )

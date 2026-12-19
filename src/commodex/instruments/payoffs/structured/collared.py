"""Collared structured payoff bounding payoff or underlying price between floor and cap (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..base import PayoffProtocol
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("CollaredStructuredPayoff",)


@dataclass(frozen=True, kw_only=True)
class CollaredStructuredPayoff(BaseStructuredPayoff):
    """Bounds either an underlying payoff ``clamp(Pi, floor, cap)`` or price collar ``Q * (clamp(S, fl, cap) - ref)``."""

    floor_level: Decimal
    cap_level: Decimal
    underlying_payoff: PayoffProtocol | None = None
    price_key: str | None = None
    reference_price: Decimal = Decimal("0")
    quantity: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        fl = _exact_decimal(self.floor_level, "floor_level")
        cp = _exact_decimal(self.cap_level, "cap_level")
        if fl > cp:
            raise ValueError(f"floor_level ({fl}) cannot exceed cap_level ({cp})")
        object.__setattr__(self, "floor_level", fl)
        object.__setattr__(self, "cap_level", cp)
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        if self.underlying_payoff is None and self.price_key is None:
            raise ValueError("CollaredStructuredPayoff requires underlying_payoff or price_key")
        object.__setattr__(self, "reference_price", _exact_decimal(self.reference_price, "reference_price"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "quantity"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.underlying_payoff is not None:
            return self.underlying_payoff.get_dependencies()
        assert self.price_key is not None
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:price",
                dependency_kind="observable",
                target_reference=self.price_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp: tuple[PayoffResult, ...] = ()
        if self.underlying_payoff is not None:
            inner = self.underlying_payoff.evaluate(context)
            comp = (inner,)
            if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=inner.status,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=inner.unresolved_requirements,
                    component_results=comp,
                )
            val = min(max(inner.value, self.floor_level), self.cap_level)
        else:
            px, ok = resolve_structured_value(context, self.price_key)
            if not ok or px is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.price_key or "price",),
                )
            clamped_px = min(max(px, self.floor_level), self.cap_level)
            val = self.quantity * (clamped_px - self.reference_price)

        signed = apply_rounding(
            val * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            component_results=comp,
        )

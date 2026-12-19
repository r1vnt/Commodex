"""Barrier rebate specifications and resolution (payable at hit or at expiry) (Section 11.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy, resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "RebateTiming",
    "RebateSpec",
    "RebateOutcome",
    "resolve_rebate",
)


class RebateTiming(StrEnum):
    """When a barrier rebate becomes contractually payable (Section 11.3)."""

    AT_HIT = "at_hit"
    AT_EXPIRY = "at_expiry"


@dataclass(frozen=True, slots=True, kw_only=True)
class RebateSpec:
    """Contractual rebate payable upon knock-out or upon expiry of an unactivated knock-in."""

    currency: str
    amount: Decimal | None = None
    amount_reference: str | None = None
    timing: RebateTiming = RebateTiming.AT_EXPIRY

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "RebateSpec.currency"))
        amt = _exact_decimal(self.amount, "amount") if self.amount is not None else None
        if amt is not None and amt < Decimal("0"):
            raise ValueError(f"RebateSpec.amount must be >= 0 (got {amt})")
        object.__setattr__(self, "amount", amt)
        if self.amount_reference is not None:
            object.__setattr__(self, "amount_reference", _text(self.amount_reference, "amount_reference"))
        if self.amount is None and self.amount_reference is None:
            raise ValueError("RebateSpec requires either amount or amount_reference")
        t = self.timing if isinstance(self.timing, RebateTiming) else RebateTiming(str(self.timing))
        object.__setattr__(self, "timing", t)


@dataclass(frozen=True, slots=True, kw_only=True)
class RebateOutcome:
    """Evaluated contractual rebate outcome."""

    payable: bool
    amount: Decimal
    currency: str
    timing: RebateTiming
    trigger_time: datetime | None = None


def resolve_rebate(
    spec: RebateSpec | None,
    context: Any,
    *,
    payable: bool,
    trigger_time: datetime | None = None,
) -> tuple[RebateOutcome | None, tuple[str, ...]]:
    """Resolve rebate amount when ``payable=True``; returns ``(outcome, unresolved_keys)``."""
    if spec is None:
        return None, ()
    if not payable:
        return RebateOutcome(payable=False, amount=Decimal("0"), currency=spec.currency, timing=spec.timing), ()

    amt, ok = resolve_linear_input(context, spec.amount_reference, static_value=spec.amount, is_parameter=True)
    if not ok or amt is None:
        return None, (spec.amount_reference or "rebate_amount",)
    return (
        RebateOutcome(
            payable=True,
            amount=amt,
            currency=spec.currency,
            timing=spec.timing,
            trigger_time=trigger_time if spec.timing is RebateTiming.AT_HIT else None,
        ),
        (),
    )

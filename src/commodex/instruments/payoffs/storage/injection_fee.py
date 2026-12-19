"""Variable storage injection / charging fee specification (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "InjectionFeeSpec",
    "compute_injection_fee",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InjectionFeeSpec:
    """Per-unit and/or flat fee charged when injecting/charging commodity into storage."""

    rate_per_unit: Decimal | None = Decimal("0")
    rate_key: str | None = None
    flat_fee_when_active: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if self.rate_per_unit is not None:
            r = _exact_decimal(self.rate_per_unit, "rate_per_unit")
            if r < Decimal("0"):
                raise ValueError("rate_per_unit must be >= 0")
            object.__setattr__(self, "rate_per_unit", r)
        if self.rate_key is not None:
            object.__setattr__(self, "rate_key", _text(self.rate_key, "rate_key"))
        if self.rate_per_unit is None and self.rate_key is None:
            raise ValueError("InjectionFeeSpec requires rate_per_unit or rate_key")
        ff = _exact_decimal(self.flat_fee_when_active, "flat_fee_when_active")
        if ff < Decimal("0"):
            raise ValueError("flat_fee_when_active must be >= 0")
        object.__setattr__(self, "flat_fee_when_active", ff)


def compute_injection_fee(
    q_in: Decimal,
    spec: InjectionFeeSpec | None,
    context: Any = None,
) -> tuple[Decimal | None, tuple[str, ...]]:
    if spec is None:
        return Decimal("0"), ()
    qi = _exact_decimal(q_in, "q_in")
    if qi == Decimal("0"):
        return Decimal("0"), ()
    rate, ok = resolve_linear_input(context, spec.rate_key, static_value=spec.rate_per_unit, is_parameter=True)
    if not ok or rate is None:
        return None, (spec.rate_key or "injection_fee_rate",)
    return qi * rate + spec.flat_fee_when_active, ()

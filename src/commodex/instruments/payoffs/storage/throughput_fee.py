"""Throughput and cycling-degradation fee specification (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "ThroughputFeeBasis",
    "ThroughputFeeSpec",
    "compute_throughput_fee",
)


class ThroughputFeeBasis(StrEnum):
    """Whether throughput fee applies to injection + withdrawal, withdrawal only (e.g. battery cycling), or injection only."""

    BOTH = "both"
    WITHDRAWAL_ONLY = "withdrawal_only"
    INJECTION_ONLY = "injection_only"


@dataclass(frozen=True, slots=True, kw_only=True)
class ThroughputFeeSpec:
    """Throughput / degradation fee charged per unit of storage throughput."""

    rate_per_unit: Decimal | None = Decimal("0")
    rate_key: str | None = None
    basis: ThroughputFeeBasis = ThroughputFeeBasis.BOTH

    def __post_init__(self) -> None:
        if self.rate_per_unit is not None:
            r = _exact_decimal(self.rate_per_unit, "rate_per_unit")
            if r < Decimal("0"):
                raise ValueError("rate_per_unit must be >= 0")
            object.__setattr__(self, "rate_per_unit", r)
        if self.rate_key is not None:
            object.__setattr__(self, "rate_key", _text(self.rate_key, "rate_key"))
        if self.rate_per_unit is None and self.rate_key is None:
            raise ValueError("ThroughputFeeSpec requires rate_per_unit or rate_key")
        b = self.basis if isinstance(self.basis, ThroughputFeeBasis) else ThroughputFeeBasis(str(self.basis))
        object.__setattr__(self, "basis", b)


def compute_throughput_fee(
    q_in: Decimal,
    q_out: Decimal,
    spec: ThroughputFeeSpec | None,
    context: Any = None,
) -> tuple[Decimal | None, tuple[str, ...]]:
    if spec is None:
        return Decimal("0"), ()
    qi = _exact_decimal(q_in, "q_in")
    qo = _exact_decimal(q_out, "q_out")
    if spec.basis is ThroughputFeeBasis.BOTH:
        vol = qi + qo
    elif spec.basis is ThroughputFeeBasis.WITHDRAWAL_ONLY:
        vol = qo
    else:
        vol = qi
    if vol == Decimal("0"):
        return Decimal("0"), ()
    rate, ok = resolve_linear_input(context, spec.rate_key, static_value=spec.rate_per_unit, is_parameter=True)
    if not ok or rate is None:
        return None, (spec.rate_key or "throughput_fee_rate",)
    return vol * rate, ()

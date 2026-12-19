"""Shared immutable base and return-definition models for cliquet payoffs (Section 16.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..primitives.logarithms import ln
from ..primitives.types import _exact_decimal

__all__ = (
    "CliquetReturnDefinition",
    "CliquetPeriodSpec",
    "compute_period_return",
    "clip_return",
)


class CliquetReturnDefinition(StrEnum):
    """Contractual return calculation supporting both positive-only and non-positive commodity prices."""

    SIMPLE_PERCENTAGE = "simple_percentage"  # (S_i / S_{i-1}) - 1; requires S_{i-1} > 0
    ABSOLUTE_DIFFERENCE = "absolute_difference"  # S_i - S_{i-1}; safe for negative/zero prices
    NORMALISED_DIFFERENCE = "normalised_difference"  # (S_i - S_{i-1}) / D; safe for negative/zero prices
    LOGARITHMIC = "logarithmic"  # ln(S_i / S_{i-1}); requires S_i > 0 and S_{i-1} > 0


@dataclass(frozen=True, slots=True, kw_only=True)
class CliquetPeriodSpec:
    """Single reset period ``[t_{i-1}, t_i]`` with optional local floor ``f_i`` and local cap ``c_i``."""

    period_id: str
    start_price_key: str
    end_price_key: str
    local_floor: Decimal | None = None
    local_cap: Decimal | None = None
    weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        object.__setattr__(self, "start_price_key", _text(self.start_price_key, "start_price_key"))
        object.__setattr__(self, "end_price_key", _text(self.end_price_key, "end_price_key"))
        lf = _exact_decimal(self.local_floor, "local_floor") if self.local_floor is not None else None
        lc = _exact_decimal(self.local_cap, "local_cap") if self.local_cap is not None else None
        if lf is not None and lc is not None and lf > lc:
            raise ValueError(f"Period {self.period_id!r} local_floor ({lf}) cannot exceed local_cap ({lc})")
        object.__setattr__(self, "local_floor", lf)
        object.__setattr__(self, "local_cap", lc)
        w = _exact_decimal(self.weight, "weight")
        if w <= Decimal("0"):
            raise ValueError(f"Period {self.period_id!r} weight must be > 0 (got {w})")
        object.__setattr__(self, "weight", w)


def compute_period_return(
    start_price: Decimal,
    end_price: Decimal,
    *,
    definition: CliquetReturnDefinition = CliquetReturnDefinition.SIMPLE_PERCENTAGE,
    reference_denominator: Decimal | None = None,
) -> Decimal:
    """Compute a single cliquet reset period return under ``definition``."""
    s0 = _exact_decimal(start_price, "start_price")
    s1 = _exact_decimal(end_price, "end_price")

    if definition is CliquetReturnDefinition.SIMPLE_PERCENTAGE:
        if s0 <= Decimal("0"):
            raise ValueError(
                f"SIMPLE_PERCENTAGE cliquet return requires start_price > 0 (got {s0}); "
                "use ABSOLUTE_DIFFERENCE or NORMALISED_DIFFERENCE for non-positive commodity prices"
            )
        return (s1 / s0) - Decimal("1")

    if definition is CliquetReturnDefinition.ABSOLUTE_DIFFERENCE:
        return s1 - s0

    if definition is CliquetReturnDefinition.NORMALISED_DIFFERENCE:
        if reference_denominator is None:
            raise ValueError("NORMALISED_DIFFERENCE requires an explicit positive reference_denominator")
        d = _exact_decimal(reference_denominator, "reference_denominator")
        if d <= Decimal("0"):
            raise ValueError(f"reference_denominator must be > 0 (got {d})")
        return (s1 - s0) / d

    # LOGARITHMIC
    if s0 <= Decimal("0") or s1 <= Decimal("0"):
        raise ValueError(
            f"LOGARITHMIC cliquet return requires strictly positive prices (got start={s0}, end={s1})"
        )
    return ln(s1 / s0).value


def clip_return(
    value: Decimal,
    *,
    floor: Decimal | None = None,
    cap: Decimal | None = None,
) -> Decimal:
    """Apply ``min(cap, max(floor, value))`` with exact Decimal bounds."""
    out = _exact_decimal(value, "value")
    if floor is not None:
        fl = _exact_decimal(floor, "floor")
        if out < fl:
            out = fl
    if cap is not None:
        cp = _exact_decimal(cap, "cap")
        if out > cp:
            out = cp
    return out

"""Rate-based physical quantity payoff ``Q = R * delta_t`` using Core Units dimensional algebra (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..linear.base import resolve_linear_input
from ..primitives.dimensional import convert_dimensional_value, multiply_dimensional, validate_unit_string
from ..primitives.types import DimensionalValue, _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = (
    "compute_rate_quantity",
    "RateBasedQuantityPayoff",
)


def compute_rate_quantity(
    rate: Decimal,
    rate_unit: str,
    duration: Decimal,
    duration_unit: str,
    target_quantity_unit: str,
) -> Decimal:
    """Multiply ``rate [rate_unit]`` by ``duration [duration_unit]`` and convert to ``target_quantity_unit``."""
    r = _exact_decimal(rate, "rate")
    d = _exact_decimal(duration, "duration")
    if d < Decimal("0"):
        raise ValueError(f"duration must be >= 0 (got {d})")
    prod = multiply_dimensional(DimensionalValue(r, rate_unit), DimensionalValue(d, duration_unit))
    converted = convert_dimensional_value(prod, target_quantity_unit)
    return converted.value


@dataclass(frozen=True, kw_only=True)
class RateBasedQuantityPayoff(BaseQuantityPayoff):
    """Natural gas and power rate-times-duration quantity ``Q = R * delta_t`` (e.g. ``10 MW * 24 h = 240 MWh``)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.QUANTITY, PayoffCapability.LINEAR}
    )

    rate_unit: str
    duration_unit: str
    delivery_rate: Decimal | None = None
    delivery_rate_key: str | None = None
    duration: Decimal | None = None
    duration_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ru = _text(self.rate_unit, "rate_unit")
        du = _text(self.duration_unit, "duration_unit")
        validate_unit_string(ru)
        validate_unit_string(du)
        object.__setattr__(self, "rate_unit", ru)
        object.__setattr__(self, "duration_unit", du)
        if self.delivery_rate is not None:
            object.__setattr__(self, "delivery_rate", _exact_decimal(self.delivery_rate, "delivery_rate"))
        if self.delivery_rate_key is not None:
            object.__setattr__(self, "delivery_rate_key", _text(self.delivery_rate_key, "delivery_rate_key"))
        if self.delivery_rate is None and self.delivery_rate_key is None:
            raise ValueError("RateBasedQuantityPayoff requires delivery_rate or delivery_rate_key")
        if self.duration is not None:
            d = _exact_decimal(self.duration, "duration")
            if d < Decimal("0"):
                raise ValueError("duration must be >= 0")
            object.__setattr__(self, "duration", d)
        if self.duration_key is not None:
            object.__setattr__(self, "duration_key", _text(self.duration_key, "duration_key"))
        if self.duration is None and self.duration_key is None:
            raise ValueError("RateBasedQuantityPayoff requires duration or duration_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.delivery_rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:rate",
                    dependency_kind="observable",
                    target_reference=self.delivery_rate_key,
                )
            )
        if self.duration_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:duration",
                    dependency_kind="parameter",
                    target_reference=self.duration_key,
                )
            )
        return tuple(deps)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        r, ok_r = resolve_linear_input(context, self.delivery_rate_key, static_value=self.delivery_rate, is_parameter=True)
        d, ok_d = resolve_linear_input(context, self.duration_key, static_value=self.duration, is_parameter=True)
        missing: list[str] = []
        if not ok_r or r is None:
            missing.append(self.delivery_rate_key or "delivery_rate")
        if not ok_d or d is None:
            missing.append(self.duration_key or "duration")
        if missing or r is None or d is None:
            return QuantityEvaluation(
                is_complete=False,
                is_partial=(r is not None) != (d is not None),
                unit=self.quantity_unit,
                basis=QuantityBasis.RATE_BASED,
                unresolved=tuple(missing),
            )
        qty = compute_rate_quantity(r, self.rate_unit, d, self.duration_unit, self.quantity_unit)
        return QuantityEvaluation(
            is_complete=True,
            quantity=qty,
            unit=self.quantity_unit,
            basis=QuantityBasis.RATE_BASED,
            diagnostics=(
                f"rate={format(r.normalize(), 'f')} {self.rate_unit}",
                f"duration={format(d.normalize(), 'f')} {self.duration_unit}",
            ),
        )

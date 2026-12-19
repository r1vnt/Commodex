"""Per-leg unit, quotation-scale, and FX normalisation for commodity spreads (Section 13.2 & 13.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import _normalize_ccy, resolve_linear_input
from ..primitives.dimensional import convert_dimensional_value, validate_unit_string
from ..primitives.types import DimensionalValue, _exact_decimal

__all__ = (
    "LegNormalisationSpec",
    "normalise_leg_price",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class LegNormalisationSpec:
    """Explicit contractual conversion bringing a spread leg price onto the common spread currency/unit basis."""

    quotation_factor: Decimal = Decimal("1")
    source_unit: str | None = None
    target_unit: str | None = None
    source_currency: str | None = None
    target_currency: str | None = None
    fx_reference: str | None = None
    fixed_fx_rate: Decimal | None = None

    def __post_init__(self) -> None:
        qf = _exact_decimal(self.quotation_factor, "quotation_factor")
        if qf <= Decimal("0"):
            raise ValueError(f"quotation_factor must be > 0 (got {qf})")
        object.__setattr__(self, "quotation_factor", qf)
        if self.source_unit is not None:
            u = _text(self.source_unit, "source_unit")
            validate_unit_string(u)
            object.__setattr__(self, "source_unit", u)
        if self.target_unit is not None:
            u = _text(self.target_unit, "target_unit")
            validate_unit_string(u)
            object.__setattr__(self, "target_unit", u)
        if self.source_currency is not None:
            object.__setattr__(self, "source_currency", _normalize_ccy(self.source_currency, "source_currency"))
        if self.target_currency is not None:
            object.__setattr__(self, "target_currency", _normalize_ccy(self.target_currency, "target_currency"))
        if self.fx_reference is not None:
            object.__setattr__(self, "fx_reference", _text(self.fx_reference, "fx_reference"))
        if self.fixed_fx_rate is not None:
            fx = _exact_decimal(self.fixed_fx_rate, "fixed_fx_rate")
            if fx <= Decimal("0"):
                raise ValueError(f"fixed_fx_rate must be > 0 (got {fx})")
            object.__setattr__(self, "fixed_fx_rate", fx)
        if (
            self.source_currency is not None
            and self.target_currency is not None
            and self.source_currency != self.target_currency
            and self.fx_reference is None
            and self.fixed_fx_rate is None
        ):
            raise ValueError(
                f"Currency normalisation from {self.source_currency!r} to {self.target_currency!r} "
                "requires fx_reference or fixed_fx_rate"
            )


def normalise_leg_price(
    raw_price: Decimal,
    spec: LegNormalisationSpec | None,
    context: Any,
) -> tuple[Decimal | None, tuple[str, ...]]:
    """Apply quotation scaling, Core Units conversion, and explicit FX conversion to ``raw_price``."""
    if spec is None:
        return raw_price, ()

    val = raw_price * spec.quotation_factor

    if spec.source_unit is not None and spec.target_unit is not None and spec.source_unit != spec.target_unit:
        converted = convert_dimensional_value(DimensionalValue(val, spec.source_unit), spec.target_unit)
        val = converted.value

    if spec.source_currency is not None and spec.target_currency is not None and spec.source_currency != spec.target_currency:
        if spec.fixed_fx_rate is not None:
            fx = spec.fixed_fx_rate
        else:
            fx, ok = resolve_linear_input(context, spec.fx_reference)
            if not ok or fx is None:
                return None, (spec.fx_reference or "fx_rate",)
            if fx <= Decimal("0"):
                raise ValueError(f"Resolved FX rate {spec.fx_reference!r} must be > 0 (got {fx})")
        val = val * fx

    return val, ()

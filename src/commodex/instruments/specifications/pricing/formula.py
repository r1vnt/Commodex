"""Formula-based and custom user-defined pricing specifications (no arbitrary callables)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ....core.units.registry import parse_unit
from ..identifiers import _text
from .pricing_period import PricingPeriodSpecification

__all__ = [
    "CustomPriceSpecification",
    "FormulaInputSpecification",
    "FormulaPriceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class FormulaInputSpecification:
    """Declarative input descriptor required by a registered contractual pricing formula."""

    input_name: str
    reference_id: str | None = None
    weight: Decimal | None = None
    currency: str | None = None
    unit: str | None = None
    pricing_period: PricingPeriodSpecification | None = None
    required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "input_name", _text(self.input_name, "input_name"))
        object.__setattr__(self, "reference_id", _opt_text(self.reference_id, "reference_id"))
        if self.weight is not None:
            object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.unit, "unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "unit", unit)
        if self.pricing_period is not None and not isinstance(self.pricing_period, PricingPeriodSpecification):
            raise TypeError("pricing_period must be a PricingPeriodSpecification")
        if type(self.required) is not bool:
            raise TypeError("required must be bool")


@dataclass(frozen=True, slots=True)
class FormulaPriceSpecification:
    """Declarative pricing specification referencing a registered formula and its required inputs."""

    formula_id: str
    required_inputs: tuple[FormulaInputSpecification, ...]
    formula_version: str | None = None
    constant_offset: Decimal = Decimal("0")
    currency: str | None = None
    quotation_unit: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "formula_id", _text(self.formula_id, "formula_id"))
        inputs = tuple(self.required_inputs)
        if not inputs:
            raise ValueError("FormulaPriceSpecification requires at least one required_input")
        if any(not isinstance(i, FormulaInputSpecification) for i in inputs):
            raise TypeError("required_inputs must contain FormulaInputSpecification instances")
        if len({i.input_name for i in inputs}) != len(inputs):
            raise ValueError("Formula input names must be unique")
        object.__setattr__(self, "required_inputs", inputs)
        object.__setattr__(self, "formula_version", _opt_text(self.formula_version, "formula_version"))
        object.__setattr__(self, "constant_offset", _exact_decimal(self.constant_offset, "constant_offset"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a Mapping")
        object.__setattr__(self, "parameters", cast(Mapping[str, object], freeze_audit_value(self.parameters)))


@dataclass(frozen=True, slots=True)
class CustomPriceSpecification:
    """User-defined contractual pricing specification referencing an external pricing convention."""

    convention_id: str
    convention_version: str | None = None
    required_references: tuple[str, ...] = ()
    currency: str | None = None
    quotation_unit: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", _text(self.convention_id, "convention_id"))
        object.__setattr__(self, "convention_version", _opt_text(self.convention_version, "convention_version"))
        refs = tuple(dict.fromkeys(_text(r, "required_references[]") for r in self.required_references))
        object.__setattr__(self, "required_references", refs)
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("parameters must be a Mapping")
        object.__setattr__(self, "parameters", cast(Mapping[str, object], freeze_audit_value(self.parameters)))

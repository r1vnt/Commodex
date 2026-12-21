"""Explicit, lossless contractual normalisation. No implicit FX or tick rounding."""
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

from ..base.normalisation import _currency as normalise_currency, _unit as normalise_unit
from .exceptions import PayoffInputError, PayoffQuantityError
from .primitives.types import DimensionalValue, _exact_decimal
from .primitives.dimensional import convert_dimensional_value, validate_unit_string
from .types import _freeze_mapping


def normalise_price(amount, unit, *, scale=Decimal(1), target_unit=None):
    factor = _exact_decimal(scale, "scale")
    if factor <= 0:
        raise PayoffInputError("Quotation scale must be positive")
    validate_unit_string(unit)
    value = DimensionalValue(_exact_decimal(amount) * factor, unit=unit)
    return convert_dimensional_value(value, target_unit) if target_unit else value


def normalise_quantity(amount, unit, *, target_unit=None):
    if _exact_decimal(amount) < 0:
        raise PayoffQuantityError("Unsigned quantity cannot be negative")
    return normalise_price(amount, unit, target_unit=target_unit)


def normalise_parameters(parameters):
    def visit(key, value):
        if isinstance(value, Mapping):
            obj = {k: visit(k, v) for k, v in value.items()}
            if "amount" in obj and "unit" in obj:
                obj["amount"] = _exact_decimal(obj["amount"])
            return obj
        if isinstance(value, (tuple, list)):
            return tuple(visit(key, v) for v in value)
        if key == "currency":
            return normalise_currency(value)
        if key == "unit":
            return normalise_unit(value)
        if key in {"strike", "quantity", "price", "multiplier", "weight", "rate"}:
            return _exact_decimal(value, key)
        return value

    return _freeze_mapping(visit("", parameters))


def normalise_payoff(definition):
    return replace(definition, parameters=normalise_parameters(definition.parameters),
                   currency=normalise_currency(definition.currency) if definition.currency else None,
                   unit=normalise_unit(definition.unit) if definition.unit else None)

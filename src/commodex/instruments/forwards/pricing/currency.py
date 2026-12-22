"""Convert source quotations before comparing them. Payment FX is independent.

A basis compares two reference prices, so both must first be expressed in
the contract's currency and quotation unit. Currency conversion uses an agreed
FX methodology and fixing. Unit conversion between compatible units (gallons
and barrels, kilograms and tonnes) is exact; between different physical
dimensions (tonnes and barrels, MMBtu and MWh of a specific fuel) it needs an
explicit contractual :class:`QuotationConversion`, such as an agreed density.
"""

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.currencies import FXFixing
from ...cashflows.money import Money, _exact_decimal
from ...payoffs.primitives.dimensional import DimensionalValue
from ...specifications.identifiers import _text
from ...spot.pricing.currency import settlement_amount
from ..exceptions import ForwardValidationError

__all__ = ["QuotationConversion", "comparable_price"]


@dataclass(frozen=True, slots=True, kw_only=True)
class QuotationConversion:
    """An agreed quantity conversion: one ``from_unit`` equals ``factor`` ``to_unit``.

    For example ``QuotationConversion(from_unit="t", to_unit="bbl", factor=7.33,
    reference="density 0.86 kg/l")`` restates a $/t price per barrel.
    """

    from_unit: str
    to_unit: str
    factor: Decimal
    reference: str

    def __post_init__(self):
        object.__setattr__(self, "from_unit", _text(self.from_unit, "from_unit"))
        object.__setattr__(self, "to_unit", _text(self.to_unit, "to_unit"))
        object.__setattr__(self, "factor", _exact_decimal(self.factor, "conversion factor"))
        object.__setattr__(self, "reference", _text(self.reference, "conversion reference"))
        if self.factor <= 0:
            raise ForwardValidationError("A quotation conversion factor must be positive")

    def to_parameters(self):
        return {"from_unit": self.from_unit, "to_unit": self.to_unit, "factor": str(self.factor),
                "reference": self.reference}

    @classmethod
    def from_parameters(cls, data):
        return cls(**data)

    def apply(self, value: DimensionalValue, currency: str) -> DimensionalValue:
        """Restate a ``currency``-per-``from_unit`` price per ``to_unit``."""
        per_from = value.to_unit(f"{currency}/{self.from_unit}").value
        return DimensionalValue(per_from / self.factor, f"{currency}/{self.to_unit}")


def comparable_price(result, target, *, methodology, fixing, cutoff, conversion=None):
    """``result``'s unit price in ``target``'s currency and quotation unit, or None while FX is unknown."""
    source_currency = result.currency
    unit = result.quotation_unit
    value = DimensionalValue(result.unit_price, unit)
    if source_currency != target.currency:
        if not methodology:
            raise ForwardValidationError("Cross-currency basis requires an FX methodology")
        if fixing is None or cutoff is None:
            return None
        if not isinstance(fixing, FXFixing) or fixing.methodology != methodology:
            raise ForwardValidationError("Unexpected basis FX fixing")
        # Convert currency subunits first, retaining the source denominator.
        denominator = unit.split("/", 1)[1]
        amount = value.to_unit(f"{source_currency}/{denominator}").value
        converted = settlement_amount(Money(amount, source_currency), target.currency,
                                      fx_fixing=fixing, as_of=cutoff)
        if converted is None:
            return None
        value = DimensionalValue(converted.amount, f"{target.currency}/{denominator}")
    if conversion is not None:
        if not isinstance(conversion, QuotationConversion):
            conversion = QuotationConversion.from_parameters(conversion)
        value = conversion.apply(value, target.currency)
    try:
        return value.to_unit(target.quotation_unit)
    except Exception as exc:
        raise ForwardValidationError(
            f"Cannot compare a {value.unit} price with {target.quotation_unit} without an agreed QuotationConversion"
        ) from exc

"""Quotation labels bound to Core Units, with explicit currency subunits.

Generic allowance, certificate and index-point labels count contractual units.
Use a programme-specific Core unit (for example UK_allowance) for conversion.
"""

from dataclasses import dataclass
from functools import lru_cache

from ..identifiers import _text
from .price_scale import BASIS_POINTS, GB_PENCE, US_CENTS, PriceScale

_LABELS = {
    "troy ounce": "troy_ounce", "tCO₂e": "tCO2e", "lb U₃O₈": "lb_U3O8",
    "lb U3O8": "lb_U3O8", "m³": "m^3", "acre-foot": "acre_foot",
    "index point": "count", "index points": "count", "allowance": "count",
    "certificate": "count",
}
_MINOR = {"GBp": GB_PENCE, "GBP_penny": GB_PENCE, "USc": US_CENTS,
          "USD_cent": US_CENTS, "US cents": US_CENTS, "cents": US_CENTS, "Cents": US_CENTS}


@lru_cache(maxsize=256)
def _resolve(label, currency):
    from ....core.units import Q_
    from ....core.units.currencies import parse_currency

    major = parse_currency(currency).code
    if label in ("points", "index points", "basis points"):
        scale = BASIS_POINTS if label == "basis points" else PriceScale.dimensionless(label)
        return "basis_point" if label == "basis points" else "count", scale
    numerator, sep, denominator = label.partition("/")
    if not sep:
        numerator, denominator = major, label
    numerator = numerator.strip()
    scale = _MINOR.get(numerator)
    if scale is None:
        if numerator != major:
            raise ValueError("Quoted currency differs from settlement currency")
        scale = PriceScale.major(major)
        token = major
    else:
        if scale.major_currency != major:
            raise ValueError("Currency subunit does not match currency")
        token = "USD_cent" if major == "USD" else "GBP_penny"
    parts = [_text(part, "denominator") for part in denominator.split("/")]
    expression = "/".join([token, *(_LABELS.get(part, part) for part in parts)])
    unit = Q_(1, expression)
    if {k: v for k, v in unit.dimensionality.items() if k.startswith("[currency_")} != {
        f"[currency_{major}]": 1
    }:
        raise ValueError("Invalid quotation currency dimension")
    return expression, scale


@dataclass(frozen=True, slots=True)
class PriceUnit:
    quotation_unit: str
    currency: str

    def __post_init__(self):
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        _resolve(self.quotation_unit, self.currency)

    @property
    def unit(self):
        from ....core.units import Q_

        return Q_(1, _resolve(self.quotation_unit, self.currency)[0]).units

    @property
    def scale(self) -> PriceScale:
        return _resolve(self.quotation_unit, self.currency)[1]

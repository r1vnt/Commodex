"""Commercial quote scale conventions and Units-delegated subunit conversions.

Distinguishes market quote scales—such as US cents per bushel versus USD per
bushel, or GBp per therm versus GBP per therm. Dimensional and currency-subunit
conversion is delegated to :mod:`commodex.core.units`, while this module defines
the commercial market interpretation of the quote scale.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "PriceScale",
    "convert_quote_price_with_units",
    "from_major_currency_price",
    "to_major_currency_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class PriceScale:
    """Commercial scale describing quote currency/subunit vs. major currency unit.

    Examples:
    - ``US cents/bushel``: ``quote_currency="USc"``, ``major_currency="USD"``,
      ``minor_unit_factor=Decimal("0.01")``, ``pint_quote_unit="USD_cent/bushel"``,
      ``pint_major_unit="USD/bushel"``.
    - ``USD/bushel``: ``quote_currency="USD"``, ``major_currency="USD"``,
      ``minor_unit_factor=Decimal("1")``, ``pint_quote_unit="USD/bushel"``,
      ``pint_major_unit="USD/bushel"``.
    - ``GBp/therm``: ``quote_currency="GBp"``, ``major_currency="GBP"``,
      ``minor_unit_factor=Decimal("0.01")``, ``pint_quote_unit="GBp/therm"``,
      ``pint_major_unit="GBP/therm"``.
    """

    scale_label: str
    quote_currency: str | None = None
    major_currency: str | None = None
    minor_unit_factor: Decimal = Decimal(1)
    pint_quote_unit: str | None = None
    pint_major_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scale_label", _text(self.scale_label, "scale_label"))
        q_ccy = _opt_text(self.quote_currency, "quote_currency")
        m_ccy = _opt_text(self.major_currency, "major_currency")
        if (q_ccy is None) != (m_ccy is None):
            raise ValueError("quote_currency and major_currency must both be set or both be None")
        object.__setattr__(self, "quote_currency", q_ccy)
        object.__setattr__(self, "major_currency", m_ccy)
        factor = _decimal(
            self.minor_unit_factor, "minor_unit_factor", allow_negative=False, allow_zero=False
        )
        if q_ccy is not None and q_ccy == m_ccy and factor != Decimal(1):
            raise ValueError(
                "minor_unit_factor must equal 1 when quote_currency equals major_currency"
            )
        object.__setattr__(self, "minor_unit_factor", factor)
        object.__setattr__(
            self, "pint_quote_unit", _opt_text(self.pint_quote_unit, "pint_quote_unit")
        )
        object.__setattr__(
            self, "pint_major_unit", _opt_text(self.pint_major_unit, "pint_major_unit")
        )

    @property
    def is_minor_unit(self) -> bool:
        """Return ``True`` when the quotation is expressed in a currency minor unit (e.g. cents/pence)."""
        return self.minor_unit_factor != Decimal(1)

    @classmethod
    def major(
        cls,
        currency: str,
        *,
        scale_label: str | None = None,
        pint_unit: str | None = None,
    ) -> PriceScale:
        """Create a major-currency scale (factor = 1)."""
        ccy = _text(currency, "currency")
        return cls(
            scale_label=scale_label or ccy,
            quote_currency=ccy,
            major_currency=ccy,
            minor_unit_factor=Decimal(1),
            pint_quote_unit=pint_unit,
            pint_major_unit=pint_unit,
        )

    @classmethod
    def minor(
        cls,
        quote_currency: str,
        major_currency: str,
        *,
        divisor: Decimal | int = 100,
        scale_label: str | None = None,
        pint_quote_unit: str | None = None,
        pint_major_unit: str | None = None,
    ) -> PriceScale:
        """Create a minor-unit currency scale such as ``USc -> USD`` or ``GBp -> GBP``."""
        div = _decimal(divisor, "divisor", allow_negative=False, allow_zero=False)
        return cls(
            scale_label=scale_label or f"{quote_currency} (1/{div} {major_currency})",
            quote_currency=quote_currency,
            major_currency=major_currency,
            minor_unit_factor=Decimal(1) / div,
            pint_quote_unit=pint_quote_unit,
            pint_major_unit=pint_major_unit,
        )

    @classmethod
    def dimensionless(cls, scale_label: str, *, factor: Decimal | int = Decimal(1)) -> PriceScale:
        """Create a non-currency scale (index points, percentage of benchmark, basis points)."""
        return cls(
            scale_label=scale_label,
            quote_currency=None,
            major_currency=None,
            minor_unit_factor=_decimal(factor, "factor", allow_negative=False, allow_zero=False),
        )


def _units_convert_decimal(value: Decimal, from_unit: str, to_unit: str) -> Decimal:
    """Delegate dimensional/subunit conversion to ``commodex.core.units``."""
    from ...units import Q_

    # Convert unit factor (1 from_unit -> to_unit) via core.units, then multiply in exact Decimal.
    unit_factor = Decimal(str(Q_(1, from_unit).to(to_unit).magnitude))
    return value * unit_factor


def to_major_currency_price(quoted_price: Decimal | int, scale: PriceScale) -> Decimal:
    """Convert a quoted price into major-currency terms, delegating to ``commodex.core.units`` when available."""
    if not isinstance(scale, PriceScale):
        raise TypeError("scale must be a PriceScale")
    price = _decimal(quoted_price, "quoted_price")
    if scale.pint_quote_unit is not None and scale.pint_major_unit is not None:
        if scale.pint_quote_unit == scale.pint_major_unit:
            return price
        return _units_convert_decimal(price, scale.pint_quote_unit, scale.pint_major_unit)
    return price * scale.minor_unit_factor


def from_major_currency_price(major_price: Decimal | int, scale: PriceScale) -> Decimal:
    """Convert a major-currency price into the market's quoted scale via ``commodex.core.units``."""
    if not isinstance(scale, PriceScale):
        raise TypeError("scale must be a PriceScale")
    price = _decimal(major_price, "major_price")
    if scale.pint_quote_unit is not None and scale.pint_major_unit is not None:
        if scale.pint_quote_unit == scale.pint_major_unit:
            return price
        return _units_convert_decimal(price, scale.pint_major_unit, scale.pint_quote_unit)
    return price / scale.minor_unit_factor


def convert_quote_price_with_units(
    quoted_price: Decimal | int,
    from_scale: PriceScale,
    to_scale: PriceScale,
) -> Decimal:
    """Convert a quoted price between two scales using ``commodex.core.units``."""
    if not isinstance(from_scale, PriceScale) or not isinstance(to_scale, PriceScale):
        raise TypeError("from_scale and to_scale must be PriceScale instances")
    price = _decimal(quoted_price, "quoted_price")
    if from_scale.pint_quote_unit is None or to_scale.pint_quote_unit is None:
        raise ValueError(
            "Both scales must define pint_quote_unit to perform a Units conversion"
        )
    return _units_convert_decimal(price, from_scale.pint_quote_unit, to_scale.pint_quote_unit)

"""Quotation currency specifications including currency minor-unit scaling (e.g. USc, GBp)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..identifiers import _text
from .roles import normalise_iso_currency

__all__ = [
    "QuotationCurrencySpecification",
]


@dataclass(frozen=True, slots=True)
class QuotationCurrencySpecification:
    """Market price denomination for a commodity instrument.

    Separates the ISO 4217 major currency (e.g. ``GBP``, ``USD``) from any market
    minor-unit quotation convention (e.g. ``GBp`` with factor ``100``, ``USc`` with factor ``100``).
    """

    currency: str
    minor_unit_code: str | None = None
    minor_unit_factor: Decimal = Decimal("1")
    display_precision: int | None = None
    contract_currency: str | None = None

    def __post_init__(self) -> None:
        ccy = normalise_iso_currency(self.currency, "currency")
        object.__setattr__(self, "currency", ccy)
        minor = _text(self.minor_unit_code, "minor_unit_code") if self.minor_unit_code is not None else None
        object.__setattr__(self, "minor_unit_code", minor)
        if isinstance(self.minor_unit_factor, bool) or not isinstance(self.minor_unit_factor, (Decimal, int)):
            raise TypeError("minor_unit_factor must be an exact Decimal or int")
        factor = Decimal(self.minor_unit_factor)
        if not factor.is_finite() or factor <= 0:
            raise ValueError("minor_unit_factor must be a strictly positive finite number")
        if minor is None and factor != Decimal("1"):
            raise ValueError("minor_unit_factor != 1 requires minor_unit_code to be provided")
        object.__setattr__(self, "minor_unit_factor", factor)
        if self.display_precision is not None:
            if isinstance(self.display_precision, bool) or not isinstance(self.display_precision, int):
                raise TypeError("display_precision must be an integer")
            if self.display_precision < 0:
                raise ValueError("display_precision cannot be negative")
        contract_ccy = (
            normalise_iso_currency(self.contract_currency, "contract_currency")
            if self.contract_currency is not None
            else None
        )
        object.__setattr__(self, "contract_currency", contract_ccy)

    @property
    def is_minor_unit_quoted(self) -> bool:
        return self.minor_unit_code is not None and self.minor_unit_factor != Decimal("1")

    @property
    def effective_contract_currency(self) -> str:
        return self.contract_currency or self.currency

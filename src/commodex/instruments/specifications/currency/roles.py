"""Currency roles and conversion regimes for commodity product specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..identifiers import _text

__all__ = [
    "ConversionRegime",
    "CurrencyRole",
    "CurrencyRoleAssignment",
    "normalise_iso_currency",
]


def normalise_iso_currency(value: object, name: str = "currency") -> str:
    """Validate and normalise a 3-letter ISO 4217 currency code."""
    cleaned = _text(value, name).upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO 4217 currency code, got {value!r}")
    return cleaned


class CurrencyRole(StrEnum):
    """Distinct contractual and operational currency roles on a commodity instrument."""

    QUOTATION = "quotation"
    """Market price denomination."""

    CONTRACT = "contract"
    """Contractual price denomination."""

    SETTLEMENT = "settlement"
    """Financial settlement denomination."""

    INVOICE = "invoice"
    """Commercial invoice denomination."""

    PAYMENT = "payment"
    """Actual currency transferred."""

    PREMIUM = "premium"
    """Options premium denomination."""

    MARGIN = "margin"
    """Applicable collateral denomination."""

    CLEARING = "clearing"
    """Clearing-system currency."""

    FX_REFERENCE = "fx_reference"
    """Currency conversion mechanism."""


class ConversionRegime(StrEnum):
    """How currencies across roles relate on a product specification."""

    SAME_CURRENCY = "same_currency"
    """All monetary roles share one currency with no FX conversion."""

    CROSS_CURRENCY = "cross_currency"
    """Roles span multiple currencies converted via an FX benchmark reference."""

    QUANTO = "quanto"
    """Roles span multiple currencies linked via a contractually fixed FX rate."""

    EXTERNAL_RULE = "external_rule"
    """Cross-currency conversion governed by an externally specified contractual rule."""


@dataclass(frozen=True, slots=True)
class CurrencyRoleAssignment:
    """Immutable binding of a :class:`CurrencyRole` to an ISO currency and optional subunit."""

    role: CurrencyRole | str
    currency: str
    minor_unit_code: str | None = None
    minor_unit_factor: Decimal = Decimal("1")
    notes: str = ""

    def __post_init__(self) -> None:
        role = CurrencyRole(self.role)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "currency", normalise_iso_currency(self.currency, "currency"))
        minor = _text(self.minor_unit_code, "minor_unit_code") if self.minor_unit_code is not None else None
        object.__setattr__(self, "minor_unit_code", minor)
        if isinstance(self.minor_unit_factor, bool) or not isinstance(self.minor_unit_factor, (Decimal, int)):
            raise TypeError("minor_unit_factor must be an exact Decimal or int")
        factor = Decimal(self.minor_unit_factor)
        if not factor.is_finite() or factor <= 0:
            raise ValueError("minor_unit_factor must be a strictly positive finite number")
        if minor is None and factor != Decimal("1"):
            raise ValueError("minor_unit_factor != 1 requires minor_unit_code to be specified")
        object.__setattr__(self, "minor_unit_factor", factor)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

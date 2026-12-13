"""Financial settlement currency specifications and Core SettlementCurrencyRule bridge."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.settlement import SettlementCurrencyRule
from ..identifiers import _text
from .fx_reference import FxReferenceSpecification
from .roles import ConversionRegime, normalise_iso_currency

__all__ = [
    "SettlementCurrencySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class SettlementCurrencySpecification:
    """Financial settlement denomination and optional FX / external conversion rule."""

    currency: str
    invoice_currency: str | None = None
    premium_currency: str | None = None
    conversion_regime: ConversionRegime | str | None = None
    fx_reference: FxReferenceSpecification | None = None
    external_conversion_rule_id: str | None = None
    settlement_currency_rule: SettlementCurrencyRule | None = None
    rounding_decimals: int | None = None

    def __post_init__(self) -> None:
        ccy = normalise_iso_currency(self.currency, "currency")
        object.__setattr__(self, "currency", ccy)
        inv = (
            normalise_iso_currency(self.invoice_currency, "invoice_currency")
            if self.invoice_currency is not None
            else None
        )
        prem = (
            normalise_iso_currency(self.premium_currency, "premium_currency")
            if self.premium_currency is not None
            else None
        )
        object.__setattr__(self, "invoice_currency", inv)
        object.__setattr__(self, "premium_currency", prem)
        if self.conversion_regime is not None:
            object.__setattr__(self, "conversion_regime", ConversionRegime(self.conversion_regime))
        if self.fx_reference is not None and not isinstance(self.fx_reference, FxReferenceSpecification):
            raise TypeError("fx_reference must be an FxReferenceSpecification")
        object.__setattr__(
            self,
            "external_conversion_rule_id",
            _opt_text(self.external_conversion_rule_id, "external_conversion_rule_id"),
        )
        if self.settlement_currency_rule is not None:
            if not isinstance(self.settlement_currency_rule, SettlementCurrencyRule):
                raise TypeError("settlement_currency_rule must be a SettlementCurrencyRule")
            if self.settlement_currency_rule.settlement_currency != ccy:
                raise ValueError(
                    f"settlement_currency_rule currency ({self.settlement_currency_rule.settlement_currency!r}) "
                    f"conflicts with SettlementCurrencySpecification currency ({ccy!r})"
                )
        if self.rounding_decimals is not None:
            if isinstance(self.rounding_decimals, bool) or not isinstance(self.rounding_decimals, int):
                raise TypeError("rounding_decimals must be an integer")
            if self.rounding_decimals < 0:
                raise ValueError("rounding_decimals cannot be negative")

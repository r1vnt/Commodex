"""Clearing-system and collateral margin currency specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ..identifiers import _text
from .fx_reference import FxReferenceSpecification
from .roles import normalise_iso_currency

__all__ = [
    "ClearingCurrencySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class ClearingCurrencySpecification:
    """Clearing-system currency and eligible collateral/margin currency terms."""

    clearing_currency: str
    margin_currency: str | None = None
    eligible_margin_currencies: tuple[str, ...] = ()
    clearing_house_id: str | None = None
    fx_reference: FxReferenceSpecification | None = None
    external_conversion_rule_id: str | None = None

    def __post_init__(self) -> None:
        clr = normalise_iso_currency(self.clearing_currency, "clearing_currency")
        mgn = (
            normalise_iso_currency(self.margin_currency, "margin_currency")
            if self.margin_currency is not None
            else clr
        )
        eligible = tuple(
            dict.fromkeys(
                normalise_iso_currency(c, "eligible_margin_currencies[]")
                for c in self.eligible_margin_currencies
            )
        )
        if not eligible:
            eligible = (mgn,)
        elif mgn not in eligible:
            eligible = (mgn, *eligible)

        object.__setattr__(self, "clearing_currency", clr)
        object.__setattr__(self, "margin_currency", mgn)
        object.__setattr__(self, "eligible_margin_currencies", eligible)
        object.__setattr__(self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id"))
        if self.fx_reference is not None and not isinstance(self.fx_reference, FxReferenceSpecification):
            raise TypeError("fx_reference must be an FxReferenceSpecification")
        object.__setattr__(
            self,
            "external_conversion_rule_id",
            _opt_text(self.external_conversion_rule_id, "external_conversion_rule_id"),
        )

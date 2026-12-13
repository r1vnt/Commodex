"""Quanto (contractually fixed FX conversion) currency specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..identifiers import _text
from .fx_reference import FxQuotationConvention
from .roles import CurrencyRole, normalise_iso_currency

__all__ = [
    "QuantoSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class QuantoSpecification:
    """Fixed contractual FX conversion between quotation/underlying and settlement currency."""

    source_currency: str
    target_currency: str
    fixed_fx_rate: Decimal = Decimal("1")
    quotation_convention: FxQuotationConvention | str = FxQuotationConvention.QUOTE_PER_BASE
    applies_to_roles: tuple[CurrencyRole, ...] = (
        CurrencyRole.QUOTATION,
        CurrencyRole.SETTLEMENT,
    )
    convention_id: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        src = normalise_iso_currency(self.source_currency, "source_currency")
        dst = normalise_iso_currency(self.target_currency, "target_currency")
        if src == dst:
            raise ValueError(f"QuantoSpecification requires two distinct currencies, got {src}/{dst}")
        if isinstance(self.fixed_fx_rate, bool) or not isinstance(self.fixed_fx_rate, (Decimal, int)):
            raise TypeError("fixed_fx_rate must be an exact Decimal or int")
        rate = Decimal(self.fixed_fx_rate)
        if not rate.is_finite() or rate <= 0:
            raise ValueError("fixed_fx_rate must be strictly positive and finite")
        roles = tuple(dict.fromkeys(CurrencyRole(r) for r in self.applies_to_roles))
        if not roles:
            raise ValueError("applies_to_roles must specify at least one CurrencyRole")
        object.__setattr__(self, "source_currency", src)
        object.__setattr__(self, "target_currency", dst)
        object.__setattr__(self, "fixed_fx_rate", rate)
        object.__setattr__(self, "quotation_convention", FxQuotationConvention(self.quotation_convention))
        object.__setattr__(self, "applies_to_roles", roles)
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    def covers_pair(self, source_currency: str, target_currency: str) -> bool:
        src = normalise_iso_currency(source_currency, "source_currency")
        dst = normalise_iso_currency(target_currency, "target_currency")
        return {src, dst} == {self.source_currency, self.target_currency}

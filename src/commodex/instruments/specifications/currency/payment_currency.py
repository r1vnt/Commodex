"""Payment and commercial invoice currency specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ..identifiers import _text
from .fx_reference import FxReferenceSpecification
from .roles import normalise_iso_currency

__all__ = [
    "PaymentCurrencySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class PaymentCurrencySpecification:
    """Actual currency transferred and commercial invoice currency denomination."""

    payment_currency: str
    invoice_currency: str | None = None
    permitted_payment_currencies: tuple[str, ...] = ()
    fx_reference: FxReferenceSpecification | None = None
    payment_calendar_id: str | None = None
    external_conversion_rule_id: str | None = None

    def __post_init__(self) -> None:
        pay = normalise_iso_currency(self.payment_currency, "payment_currency")
        inv = (
            normalise_iso_currency(self.invoice_currency, "invoice_currency")
            if self.invoice_currency is not None
            else pay
        )
        permitted = tuple(
            dict.fromkeys(
                normalise_iso_currency(c, "permitted_payment_currencies[]")
                for c in self.permitted_payment_currencies
            )
        )
        if not permitted:
            permitted = (pay,)
        elif pay not in permitted:
            permitted = (pay, *permitted)

        object.__setattr__(self, "payment_currency", pay)
        object.__setattr__(self, "invoice_currency", inv)
        object.__setattr__(self, "permitted_payment_currencies", permitted)
        if self.fx_reference is not None and not isinstance(self.fx_reference, FxReferenceSpecification):
            raise TypeError("fx_reference must be an FxReferenceSpecification")
        object.__setattr__(self, "payment_calendar_id", _opt_text(self.payment_calendar_id, "payment_calendar_id"))
        object.__setattr__(
            self,
            "external_conversion_rule_id",
            _opt_text(self.external_conversion_rule_id, "external_conversion_rule_id"),
        )

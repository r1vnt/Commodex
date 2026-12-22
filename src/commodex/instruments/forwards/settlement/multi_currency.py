"""Contractual currency conversion that keeps the original amount and the exact convention.

The terms name three currencies: the price's quotation currency, the
currency the amount is calculated in (contract currency) and the currency it
is paid in (settlement currency). The rate is quoted as
``1 rate_base = rate rate_quote``, so converting from ``rate_quote`` into
``rate_base`` divides. For a USD amount paid in EUR at a USD-per-EUR rate::

    C_EUR = Q (S_fix - K) / X_USD/EUR

A floating rate needs a supplied fixing from the agreed source on the agreed
date; until then the conversion is unresolved, never assumed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum
from types import MappingProxyType

from ....core.units.currencies import FXFixing
from ...cashflows.money import Money, _exact_decimal
from ..exceptions import ForwardValidationError

__all__ = [
    "DEFAULT_ROUNDING",
    "ConversionMethod",
    "ConversionRecord",
    "ConversionResult",
    "CurrencyConversionTerms",
    "CurrencyRounding",
    "convert_amount",
]


class ConversionMethod(StrEnum):
    FIXED = "fixed"
    FLOATING = "floating"
    QUANTO = "quanto"


@dataclass(frozen=True, slots=True)
class CurrencyRounding:
    """Decimal places per currency; currencies not listed use ``default``."""

    places: MappingProxyType = field(default_factory=lambda: MappingProxyType({}))
    default: int = 2
    mode: str = ROUND_HALF_EVEN

    def __post_init__(self):
        places = {str(k).upper(): int(v) for k, v in dict(self.places).items()}
        if any(v < 0 for v in places.values()) or self.default < 0:
            raise ForwardValidationError("Decimal places cannot be negative")
        object.__setattr__(self, "places", MappingProxyType(places))

    def places_for(self, currency: str) -> int:
        return self.places.get(str(currency).upper(), self.default)

    def apply(self, amount: Money) -> Money:
        step = Decimal(1).scaleb(-self.places_for(amount.currency))
        return Money(amount=amount.amount.quantize(step, rounding=self.mode), currency=amount.currency)


DEFAULT_ROUNDING = CurrencyRounding(places={"JPY": 0, "KRW": 0, "CLP": 0, "BHD": 3, "KWD": 3, "OMR": 3})


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyConversionTerms:
    quotation_currency: str
    contract_currency: str
    settlement_currency: str
    method: ConversionMethod
    rate_base: str
    rate_quote: str
    rate: Decimal | None = None
    fixing_date: date | None = None
    fixing_offset_days: int | None = None
    fixing_source: str | None = None
    methodology: str | None = None
    rounding: CurrencyRounding = DEFAULT_ROUNDING

    def __post_init__(self):
        for name in ("quotation_currency", "contract_currency", "settlement_currency", "rate_base", "rate_quote"):
            object.__setattr__(self, name, str(getattr(self, name)).upper())
        object.__setattr__(self, "method", ConversionMethod(self.method))
        if {self.rate_base, self.rate_quote} != {self.contract_currency, self.settlement_currency}:
            raise ForwardValidationError("The rate must be quoted between the contract and settlement currencies")
        if self.rate is not None:
            object.__setattr__(self, "rate", _exact_decimal(self.rate, "rate"))
            if self.rate <= 0:
                raise ForwardValidationError("A conversion rate must be positive")
        if self.method is ConversionMethod.FLOATING:
            if self.rate is not None:
                raise ForwardValidationError("A floating conversion takes its rate from a fixing")
            if not self.fixing_source:
                raise ForwardValidationError("A floating conversion needs a fixing source")
            if (self.fixing_date is None) == (self.fixing_offset_days is None):
                raise ForwardValidationError("Give either a fixing date or an offset from the settlement date")
        elif self.rate is None:
            raise ForwardValidationError(f"A {self.method.value} conversion needs its contractual rate")
        if not isinstance(self.rounding, CurrencyRounding):
            raise ForwardValidationError("Supply a currency rounding policy")

    def fixing_date_for(self, anchor: date | None) -> date | None:
        if self.fixing_date is not None:
            return self.fixing_date
        if self.fixing_offset_days is None:
            return None
        if anchor is None:
            raise ForwardValidationError("The fixing date is an offset; supply the date it is measured from")
        return anchor + timedelta(days=self.fixing_offset_days)

    def requirement(self, anchor: date | None) -> str:
        return (f"fx_fixing:{self.rate_base}/{self.rate_quote}@{self.fixing_date_for(anchor).isoformat()}"
                f":{self.fixing_source}")


@dataclass(frozen=True, slots=True)
class ConversionRecord:
    """Everything needed to reproduce the conversion."""

    original: Money
    converted: Money
    unrounded: Decimal
    rate: Decimal
    rate_base: str
    rate_quote: str
    operation: str
    method: ConversionMethod
    fixing_date: date | None = None
    source: str | None = None
    fixing: FXFixing | None = None

    @property
    def convention(self) -> str:
        sign = "/" if self.operation == "divide" else "*"
        text = (f"{self.converted.currency} = {self.original.currency} {sign} {self.rate} "
                f"({self.rate_quote} per {self.rate_base}, {self.method.value}")
        if self.source:
            text += f", {self.source}"
        if self.fixing_date:
            text += f" {self.fixing_date.isoformat()}"
        return text + ")"


@dataclass(frozen=True, slots=True)
class ConversionResult:
    record: ConversionRecord | None
    outstanding: tuple[str, ...] = ()

    @property
    def is_resolved(self) -> bool:
        return self.record is not None


def convert_amount(amount: Money, terms: CurrencyConversionTerms, *, fixing: FXFixing | None = None,
                   anchor: date | None = None, as_of: datetime | None = None) -> ConversionResult:
    """Convert a contract-currency amount; ``anchor`` is the date an offset fixing is measured from."""
    if not isinstance(amount, Money) or amount.currency != terms.contract_currency:
        raise ForwardValidationError(f"Expected an amount in {terms.contract_currency}")
    if amount.currency == terms.settlement_currency:
        return ConversionResult(ConversionRecord(amount, terms.rounding.apply(amount), amount.amount, Decimal(1),
                                                 terms.rate_base, terms.rate_quote, "none", terms.method))
    fixing_date, source, rate = None, None, terms.rate
    if terms.method is ConversionMethod.FLOATING:
        fixing_date = terms.fixing_date_for(anchor)
        source = terms.fixing_source
        if fixing is None or (as_of is not None and fixing.timestamp > as_of):
            return ConversionResult(None, (terms.requirement(anchor),))
        if not isinstance(fixing, FXFixing):
            raise ForwardValidationError("Expected an FX fixing")
        if fixing.source != terms.fixing_source:
            raise ForwardValidationError(f"The fixing must come from {terms.fixing_source}")
        if terms.methodology and fixing.methodology != terms.methodology:
            raise ForwardValidationError(f"The fixing must use the {terms.methodology} methodology")
        if fixing.timestamp.date() != fixing_date:
            raise ForwardValidationError(f"The contract fixes on {fixing_date.isoformat()}")
        pair = (fixing.base.upper(), fixing.quote.upper())
        if pair == (terms.rate_base, terms.rate_quote):
            rate = fixing.rate
        elif pair == (terms.rate_quote, terms.rate_base):
            rate = 1 / Decimal(fixing.rate)
        else:
            raise ForwardValidationError("The fixing is for another currency pair")
    operation = "multiply" if amount.currency == terms.rate_base else "divide"
    raw = amount.amount * rate if operation == "multiply" else amount.amount / rate
    converted = terms.rounding.apply(Money(amount=raw, currency=terms.settlement_currency))
    return ConversionResult(ConversionRecord(amount, converted, raw, Decimal(rate), terms.rate_base, terms.rate_quote,
                                             operation, terms.method, fixing_date, source,
                                             fixing if terms.method is ConversionMethod.FLOATING else None))

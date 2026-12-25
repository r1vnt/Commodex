"""Normalisation of symbols, units, price scales and maturities.

Everything here turns a supplied spelling into one canonical form, or
refuses. Nothing is guessed: a one- or two-digit year needs a
``YearResolutionContext``, an unknown unit spelling is returned unchanged
(units are case-sensitive: ``MWh`` is not ``mwh``), and a symbol whose root
matches several products is ambiguous.

* ``normalise_symbol`` / ``resolve_symbol``: ``" clz7 "`` → ``CLZ7`` →
  (product ``CL``, maturity ``2027-12``).
* ``normalise_unit``: ``"barrels"`` → ``bbl``.
* ``to_settlement_price`` / ``to_quoted_price``: cents ↔ dollars through the
  contract's ``price_scale``.
* ``parse_maturity``: ``2027-12``, ``Dec-27``, ``DEC27``, ``Z7``, ``Z27``,
  ``2027-Q1``, ``Q1-2027`` and ``2027-03-17``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...core.calendar.prompts.month_codes import decode_month
from ...core.calendar.prompts.year_codes import (
    YearResolutionContext,
    resolve_contract_year,
)
from ...core.calendar.types import YearMonth
from .base import FuturesProduct
from .enums import MaturityType
from .exceptions import (
    AmbiguousContractSymbolError,
    FuturesValidationError,
    InvalidMaturityError,
)
from .listing.symbols import parse_symbol
from .types import FuturesMaturity, exact_decimal

__all__ = [
    "UNIT_ALIASES",
    "ResolvedSymbol",
    "normalise_symbol",
    "normalise_unit",
    "parse_maturity",
    "resolve_symbol",
    "to_quoted_price",
    "to_settlement_price",
]

# Spelling → canonical unit. Keys are compared case-insensitively; canonical values keep their case.
UNIT_ALIASES: Mapping[str, str] = {
    "barrel": "bbl", "barrels": "bbl", "bbls": "bbl", "bbl": "bbl",
    "bushel": "bu", "bushels": "bu", "bu": "bu",
    "tonne": "t", "tonnes": "t", "metric ton": "t", "metric tons": "t", "mt": "t", "t": "t",
    "gallon": "gal", "gallons": "gal", "gal": "gal",
    "pound": "lb", "pounds": "lb", "lbs": "lb", "lb": "lb",
    "troy ounce": "ozt", "troy ounces": "ozt", "toz": "ozt", "ozt": "ozt",
    "mmbtu": "MMBtu", "megawatt hour": "MWh", "megawatt hours": "MWh", "mwh": "MWh",
    "therm": "thm", "therms": "thm",
}

_MONTHS = {name: i for i, name in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1)}


def normalise_unit(unit: str) -> str:
    """The canonical spelling of a unit; an unknown spelling is returned stripped but otherwise unchanged."""
    if not isinstance(unit, str) or not unit.strip():
        raise FuturesValidationError("A unit is a non-empty string")
    text = " ".join(unit.split())
    return UNIT_ALIASES.get(text.lower(), text)


def normalise_symbol(symbol: str) -> str:
    """Upper case with surrounding and internal whitespace removed."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise AmbiguousContractSymbolError("A symbol is a non-empty string")
    return "".join(symbol.split()).upper()


def to_settlement_price(quoted_price, economics) -> Decimal:
    """A quoted price (e.g. 455.25 cents) in settlement-currency major units (4.5525 dollars), exactly."""
    return exact_decimal(quoted_price, "quoted_price") * economics.price_scale


def to_quoted_price(settlement_price, economics) -> Decimal:
    """The inverse of :func:`to_settlement_price`."""
    return exact_decimal(settlement_price, "settlement_price") / economics.price_scale


def _year(code: str, month: int, context: YearResolutionContext | None, text: str) -> int:
    if len(code) == 4:
        return int(code)
    if context is None:
        raise InvalidMaturityError(f"{text!r} has a {len(code)}-digit year: supply a YearResolutionContext")
    year = resolve_contract_year(code, context=context, contract_month=month)
    if isinstance(year, tuple):
        raise AmbiguousContractSymbolError(f"{text!r} is ambiguous: candidate years {year}")
    return year


def parse_maturity(text, *, context: YearResolutionContext | None = None,
                   maturity_type: MaturityType | str | None = None) -> FuturesMaturity:
    """A dated maturity from its usual spellings. Chain positions (``front``, ``M1``) are refused."""
    if isinstance(text, FuturesMaturity):
        return text
    if isinstance(text, YearMonth):
        return FuturesMaturity.monthly(text.year, text.month)
    if type(text) is date:
        return FuturesMaturity.daily(text, prompt=maturity_type is not None
                                     and MaturityType(maturity_type) is MaturityType.DAILY_PROMPT)
    if not isinstance(text, str) or not text.strip():
        raise InvalidMaturityError("A maturity is a non-empty string, a YearMonth, a date or a FuturesMaturity")
    raw = text.strip()
    s = raw.upper().replace(" ", "")
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
        return parse_maturity(date(int(m[1]), int(m[2]), int(m[3])), maturity_type=maturity_type)
    if m := re.fullmatch(r"CAL-?(\d{4})", s):
        return FuturesMaturity.annual(int(m[1]))
    if m := re.fullmatch(r"\d{4}", s):
        if maturity_type is None or MaturityType(maturity_type) is not MaturityType.ANNUAL:
            raise InvalidMaturityError(f"{raw!r} is a bare year: write Cal-{s} for a calendar-year maturity, or "
                                       f"parse it for an annual product")
        return FuturesMaturity.annual(int(s))
    if m := re.fullmatch(r"CAL-?(\d{2})", s):
        return FuturesMaturity.annual(_year(m[1], 1, context, raw))
    if m := re.fullmatch(r"(\d{4})-?(\d{2})", s):
        month = int(m[2])
        if not 1 <= month <= 12:
            raise InvalidMaturityError(f"{raw!r} has no month {month}")
        return FuturesMaturity.monthly(int(m[1]), month)
    if (m := re.fullmatch(r"(\d{4})-?Q([1-4])", s)) or (m := re.fullmatch(r"Q([1-4])-?(\d{4})", s)):
        year, quarter = (int(m[1]), int(m[2])) if len(m[1]) == 4 else (int(m[2]), int(m[1]))
        return FuturesMaturity.quarterly(year, quarter)
    if m := re.fullmatch(r"([A-Z]{3})-?(\d{2}|\d{4})", s):
        if m[1] not in _MONTHS:
            raise InvalidMaturityError(f"{raw!r} does not name a month")
        month = _MONTHS[m[1]]
        return FuturesMaturity.monthly(_year(m[2], month, context, raw), month)
    if m := re.fullmatch(r"([FGHJKMNQUVXZ])(\d{1,2}|\d{4})", s):
        month = decode_month(m[1])
        return FuturesMaturity.monthly(_year(m[2], month, context, raw), month)
    raise InvalidMaturityError(f"{raw!r} is not a dated maturity (a chain position such as front or M1 is refused)")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedSymbol:
    symbol: str
    product: FuturesProduct
    maturity: FuturesMaturity


def resolve_symbol(symbol: str, products: Mapping[str, FuturesProduct] | Iterable[FuturesProduct], *,
                   context: YearResolutionContext | None = None) -> ResolvedSymbol:
    """The product and maturity a display symbol names.

    ``products`` maps symbol roots to products (or lists products, whose
    ids are their roots). The longest matching root wins, so ``CLZ7`` is
    ``CL`` and not ``C``; two products sharing a root are ambiguous.
    """
    if isinstance(products, Mapping):
        by_root = {normalise_symbol(k): v for k, v in products.items()}
        if len(by_root) != len(products):
            raise AmbiguousContractSymbolError("Two products share one root after normalisation")
    else:
        listed = list(products)
        by_root = {normalise_symbol(str(p.product_id)): p for p in listed}
        if len(by_root) != len(listed):
            raise AmbiguousContractSymbolError("Two products share one root")
    text = normalise_symbol(symbol)
    parsed = parse_symbol(text, roots=by_root, context=context)
    return ResolvedSymbol(symbol=text, product=by_root[parsed.root],
                          maturity=FuturesMaturity.monthly(parsed.contract_month.year, parsed.contract_month.month))

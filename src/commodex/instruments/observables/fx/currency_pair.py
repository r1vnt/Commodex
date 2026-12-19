"""Explicit currency-pair orientation reusing Core Units currency parsing (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ....core.units.currencies import parse_currency

__all__ = (
    "FXQuotationDirection",
    "CurrencyPair",
    "parse_currency_pair",
)


class FXQuotationDirection(StrEnum):
    """Explicit quotation orientation of an FX pair (Section 13.2)."""

    QUOTE_PER_BASE = "quote_per_base"
    BASE_PER_QUOTE = "base_per_quote"
    DIRECT = "direct"
    INDIRECT = "indirect"


def _resolve_iso_currency(code: str, *, as_of: date | None = None, allow_historical: bool = False) -> str:
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Currency code must be a non-empty string")
    cleaned = code.strip().upper()
    defn = parse_currency(cleaned, as_of=as_of, allow_historical=allow_historical)
    return defn.code


@dataclass(frozen=True, slots=True)
class CurrencyPair:
    """Directed currency pair ``base/quote``: 1 unit of ``base`` equals ``rate`` units of ``quote``."""

    base: str
    quote: str
    quotation_direction: FXQuotationDirection | str = FXQuotationDirection.QUOTE_PER_BASE

    def __post_init__(self) -> None:
        base_code = _resolve_iso_currency(self.base)
        quote_code = _resolve_iso_currency(self.quote)
        if base_code == quote_code:
            raise ValueError(
                f"CurrencyPair requires two distinct currencies (got {base_code}/{quote_code}); "
                "never treat an identity pair as a cross-currency FX rate"
            )
        object.__setattr__(self, "base", base_code)
        object.__setattr__(self, "quote", quote_code)
        object.__setattr__(
            self,
            "quotation_direction",
            FXQuotationDirection(str(self.quotation_direction).strip().lower()),
        )

    @property
    def symbol(self) -> str:
        return f"{self.base}/{self.quote}"

    @property
    def compact_symbol(self) -> str:
        return f"{self.base}{self.quote}"

    def inverted(self) -> CurrencyPair:
        """Return the inverted currency pair ``quote/base``."""
        return CurrencyPair(
            base=self.quote,
            quote=self.base,
            quotation_direction=self.quotation_direction,
        )

    def __str__(self) -> str:
        return self.symbol


def parse_currency_pair(
    pair: CurrencyPair | str,
    *,
    quotation_direction: FXQuotationDirection | str = FXQuotationDirection.QUOTE_PER_BASE,
) -> CurrencyPair:
    """Parse ``'EUR/USD'``, ``'EUR-USD'``, or ``'EURUSD'`` into a validated :class:`CurrencyPair`."""
    if isinstance(pair, CurrencyPair):
        return pair
    if not isinstance(pair, str) or not pair.strip():
        raise TypeError("pair must be a CurrencyPair or non-empty string")
    raw = pair.strip().upper()
    for sep in ("/", "-", "_"):
        if sep in raw:
            parts = [p.strip() for p in raw.split(sep)]
            if len(parts) != 2:
                raise ValueError(f"Invalid currency pair format {pair!r}")
            return CurrencyPair(parts[0], parts[1], quotation_direction=quotation_direction)
    if len(raw) == 6 and raw.isalpha():
        return CurrencyPair(raw[:3], raw[3:], quotation_direction=quotation_direction)
    raise ValueError(f"Cannot parse currency pair {pair!r}; expected 'BASE/QUOTE' or 6-letter 'BASEQUOTE'")

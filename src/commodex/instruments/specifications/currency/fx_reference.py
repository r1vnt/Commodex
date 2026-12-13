"""FX reference and currency conversion mechanism specifications."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..identifiers import _text
from .roles import normalise_iso_currency

__all__ = [
    "FxFallbackPolicy",
    "FxFixingTiming",
    "FxQuotationConvention",
    "FxReferenceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


class FxQuotationConvention(StrEnum):
    """Direction of an FX rate quote for a currency pair ``(base, quote)``."""

    QUOTE_PER_BASE = "quote_per_base"
    """Units of quote currency per 1 unit of base currency (standard ISO pair, e.g. EUR/USD)."""

    BASE_PER_QUOTE = "base_per_quote"
    """Units of base currency per 1 unit of quote currency (inverted quotation)."""


class FxFixingTiming(StrEnum):
    """Contractual timing rule identifying when the FX conversion rate is observed."""

    SPOT = "spot"
    SETTLEMENT_DATE = "settlement_date"
    INVOICE_DATE = "invoice_date"
    PRICING_PERIOD_AVERAGE = "pricing_period_average"
    PRICING_PERIOD_END = "pricing_period_end"
    TRADE_DATE = "trade_date"
    CUSTOM = "custom"


class FxFallbackPolicy(StrEnum):
    """Contractual fallback when an FX benchmark fixing is unavailable."""

    ERROR = "error"
    CARRY_FORWARD = "carry_forward"
    SUBSTITUTE_FIXING = "substitute_fixing"
    DEFER = "defer"
    EXTERNAL_RULE = "external_rule"


@dataclass(frozen=True, slots=True)
class FxReferenceSpecification:
    """Declarative FX benchmark or external conversion mechanism between two currencies."""

    base_currency: str
    quote_currency: str
    fx_benchmark_id: str | None = None
    external_conversion_rule_id: str | None = None
    provider_id: str | None = None
    quotation_convention: FxQuotationConvention | str = FxQuotationConvention.QUOTE_PER_BASE
    fixing_timing: FxFixingTiming | str = FxFixingTiming.SETTLEMENT_DATE
    fixing_calendar_id: str | None = None
    fixing_lag_days: int = 0
    averaging_window_days: int | None = None
    triangulation_currency: str | None = None
    rounding_decimals: int | None = None
    fallback_policy: FxFallbackPolicy | str = FxFallbackPolicy.ERROR
    fallback_benchmark_id: str | None = None
    allow_inverse_quote: bool = True

    def __post_init__(self) -> None:
        base = normalise_iso_currency(self.base_currency, "base_currency")
        quote = normalise_iso_currency(self.quote_currency, "quote_currency")
        if base == quote:
            raise ValueError(f"FX reference pair must connect two distinct currencies, got {base}/{quote}")
        bmk = _opt_text(self.fx_benchmark_id, "fx_benchmark_id")
        ext = _opt_text(self.external_conversion_rule_id, "external_conversion_rule_id")
        if bmk is None and ext is None:
            raise ValueError(
                "FxReferenceSpecification requires either fx_benchmark_id or external_conversion_rule_id"
            )
        object.__setattr__(self, "base_currency", base)
        object.__setattr__(self, "quote_currency", quote)
        object.__setattr__(self, "fx_benchmark_id", bmk)
        object.__setattr__(self, "external_conversion_rule_id", ext)
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "quotation_convention", FxQuotationConvention(self.quotation_convention))
        object.__setattr__(self, "fixing_timing", FxFixingTiming(self.fixing_timing))
        object.__setattr__(self, "fixing_calendar_id", _opt_text(self.fixing_calendar_id, "fixing_calendar_id"))

        if isinstance(self.fixing_lag_days, bool) or not isinstance(self.fixing_lag_days, int):
            raise TypeError("fixing_lag_days must be an integer")
        if self.fixing_lag_days < 0:
            raise ValueError("fixing_lag_days cannot be negative")

        if self.averaging_window_days is not None:
            if isinstance(self.averaging_window_days, bool) or not isinstance(self.averaging_window_days, int):
                raise TypeError("averaging_window_days must be an integer")
            if self.averaging_window_days < 1:
                raise ValueError("averaging_window_days must be at least 1")

        tri = (
            normalise_iso_currency(self.triangulation_currency, "triangulation_currency")
            if self.triangulation_currency is not None
            else None
        )
        if tri is not None and tri in (base, quote):
            raise ValueError("triangulation_currency must differ from base_currency and quote_currency")
        object.__setattr__(self, "triangulation_currency", tri)

        if self.rounding_decimals is not None:
            if isinstance(self.rounding_decimals, bool) or not isinstance(self.rounding_decimals, int):
                raise TypeError("rounding_decimals must be an integer")
            if self.rounding_decimals < 0:
                raise ValueError("rounding_decimals cannot be negative")

        fb_policy = FxFallbackPolicy(self.fallback_policy)
        object.__setattr__(self, "fallback_policy", fb_policy)
        fb_bmk = _opt_text(self.fallback_benchmark_id, "fallback_benchmark_id")
        if fb_policy is FxFallbackPolicy.SUBSTITUTE_FIXING and fb_bmk is None:
            raise ValueError("fallback_benchmark_id is required when fallback_policy='substitute_fixing'")
        object.__setattr__(self, "fallback_benchmark_id", fb_bmk)
        if type(self.allow_inverse_quote) is not bool:
            raise TypeError("allow_inverse_quote must be bool")

    @property
    def pair_code(self) -> str:
        return f"{self.base_currency}/{self.quote_currency}"

    def covers_pair(self, source_currency: str, target_currency: str) -> bool:
        """Return True if this FX reference converts ``source_currency`` to ``target_currency``."""
        src = normalise_iso_currency(source_currency, "source_currency")
        dst = normalise_iso_currency(target_currency, "target_currency")
        if src == dst:
            return True
        if (src, dst) == (self.base_currency, self.quote_currency):
            return True
        if self.allow_inverse_quote and (src, dst) == (self.quote_currency, self.base_currency):
            return True
        return False

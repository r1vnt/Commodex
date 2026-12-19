"""Immutable data structures and policies for commodity return observables (Section 15)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text

__all__ = (
    "ReturnType",
    "NegativePriceReturnPolicy",
    "MissingPeriodPolicy",
    "PricePoint",
    "ReturnObservation",
    "RollingReturnWindow",
)


class ReturnType(StrEnum):
    """Supported return transformation types (Section 15.1)."""

    SIMPLE = "simple"
    LOGARITHMIC = "logarithmic"
    PRICE_DIFFERENCE = "price_difference"
    PERCENTAGE_CHANGE = "percentage_change"
    EXCESS_RETURN = "excess_return"
    TOTAL_RETURN = "total_return"
    CUMULATIVE = "cumulative"
    NORMALISED = "normalised"


class NegativePriceReturnPolicy(StrEnum):
    """Explicit policy for handling zero or negative prices in ratio/log return calculations."""

    REQUIRE_POSITIVE_DENOMINATOR = "require_positive_denominator"
    REQUIRE_ALL_POSITIVE = "require_all_positive"
    EXPLICIT_SHIFT = "explicit_shift"
    ALLOW_NEGATIVE_DENOMINATOR = "allow_negative_denominator"


class MissingPeriodPolicy(StrEnum):
    """Policy governing missing observations in a scheduled return series (never silently forward-fills prices)."""

    RAISE = "raise"
    SKIP_PERIOD = "skip_period"
    SPAN_GAP = "span_gap"
    EMIT_MISSING = "emit_missing"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class PricePoint:
    """Immutable price observation point consumed by return transformations."""

    reference_date: date
    value: Decimal
    currency: str | None = None
    unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ReturnObservation:
    """Immutable periodic, cumulative, excess, total, or normalised return observation."""

    observable_id: str
    return_type: ReturnType | str
    start_date: date
    end_date: date
    value: Decimal | None
    start_price: Decimal | None = None
    end_price: Decimal | None = None
    currency: str | None = None
    unit: str | None = None
    explicit_shift: Decimal | None = None
    scale_reference: Decimal | None = None
    scale_label: str | None = None
    is_missing: bool = False
    gap_days: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "return_type", ReturnType(str(self.return_type).strip().lower()))
        sd = _exact_date(self.start_date, "start_date")
        ed = _exact_date(self.end_date, "end_date")
        if ed < sd:
            raise ValueError(f"end_date ({ed}) cannot precede start_date ({sd})")
        object.__setattr__(self, "start_date", sd)
        object.__setattr__(self, "end_date", ed)
        if self.value is not None:
            object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        if self.is_missing and self.value is not None:
            raise ValueError("Missing return observation cannot carry a numeric value")
        if not self.is_missing and self.value is None:
            raise ValueError("Non-missing return observation requires a numeric value")
        if self.start_price is not None:
            object.__setattr__(self, "start_price", _exact_decimal(self.start_price, "start_price"))
        if self.end_price is not None:
            object.__setattr__(self, "end_price", _exact_decimal(self.end_price, "end_price"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        if self.explicit_shift is not None:
            object.__setattr__(self, "explicit_shift", _exact_decimal(self.explicit_shift, "explicit_shift"))
        if self.scale_reference is not None:
            sr = _exact_decimal(self.scale_reference, "scale_reference")
            if sr <= 0:
                raise ValueError("scale_reference must be strictly positive")
            object.__setattr__(self, "scale_reference", sr)
        object.__setattr__(self, "scale_label", _opt_text(self.scale_label, "scale_label"))
        if isinstance(self.gap_days, bool) or not isinstance(self.gap_days, int) or self.gap_days < 0:
            raise ValueError("gap_days must be a non-negative integer")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class RollingReturnWindow:
    """Single rolling-window return summary across ``window_size`` consecutive periods."""

    observable_id: str
    return_type: ReturnType
    window_start: date
    window_end: date
    window_size: int
    value: Decimal
    period_count: int
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "return_type", ReturnType(str(self.return_type).strip().lower()))
        ws = _exact_date(self.window_start, "window_start")
        we = _exact_date(self.window_end, "window_end")
        if we < ws:
            raise ValueError("window_end cannot precede window_start")
        object.__setattr__(self, "window_start", ws)
        object.__setattr__(self, "window_end", we)
        if isinstance(self.window_size, bool) or not isinstance(self.window_size, int) or self.window_size < 1:
            raise ValueError("window_size must be a positive int")
        if isinstance(self.period_count, bool) or not isinstance(self.period_count, int) or self.period_count < 1:
            raise ValueError("period_count must be a positive int")
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

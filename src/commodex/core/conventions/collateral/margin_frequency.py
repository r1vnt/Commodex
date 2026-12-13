"""Margin valuation frequency, call cadence, and settlement-lag conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from .enums import MarginFrequencyType, MarginType

__all__ = [
    "MarginFrequencyConvention",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class MarginFrequencyConvention:
    """Contractual margin calculation frequency, call cut-offs, and delivery lag."""

    frequency: MarginFrequencyType
    margin_type: MarginType = MarginType.VARIATION_MARGIN
    valuation_time: time | None = None
    notification_cutoff_time: time | None = None
    settlement_cutoff_time: time | None = None
    timezone: str | None = None
    calendar_id: str | None = None
    delivery_lag_days: int = 1
    delivery_lag_is_business_days: bool = True
    intraday_call_enabled: bool = False
    intraday_trigger_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        freq = MarginFrequencyType(self.frequency)
        mtype = MarginType(self.margin_type)
        for t_field in ("valuation_time", "notification_cutoff_time", "settlement_cutoff_time"):
            val = getattr(self, t_field)
            if val is not None:
                _exact_time(val, t_field)
        if isinstance(self.delivery_lag_days, bool) or not isinstance(self.delivery_lag_days, int):
            raise TypeError("delivery_lag_days must be an int")
        if self.delivery_lag_days < 0:
            raise ValueError("delivery_lag_days must be non-negative")
        if type(self.delivery_lag_is_business_days) is not bool:
            raise TypeError("delivery_lag_is_business_days must be bool")
        if type(self.intraday_call_enabled) is not bool:
            raise TypeError("intraday_call_enabled must be bool")
        if freq is MarginFrequencyType.INTRADAY:
            object.__setattr__(self, "intraday_call_enabled", True)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "frequency", freq)
        object.__setattr__(self, "margin_type", mtype)
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(
            self,
            "intraday_trigger_reference",
            _opt_text(self.intraday_trigger_reference, "intraday_trigger_reference"),
        )

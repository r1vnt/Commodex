"""Contractual notice periods, anchors, and delivery-channel conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from .enums import NoticeDayCountUnit, NoticeType, OptionHolder

__all__ = [
    "NoticeRule",
    "NoticeTermsConvention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class NoticeRule:
    """Single contractual notice requirement anchored to a lifecycle event."""

    notice_type: NoticeType
    notice_period: int
    unit: NoticeDayCountUnit = NoticeDayCountUnit.BUSINESS_DAYS
    anchor_reference: str = "effective_date"
    calendar_id: str | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    required_sender: OptionHolder | None = None
    delivery_channel: str | None = None
    is_irrevocable: bool = True
    reference_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        notice_type = NoticeType(self.notice_type)
        unit = NoticeDayCountUnit(self.unit)
        if isinstance(self.notice_period, bool) or not isinstance(self.notice_period, int):
            raise TypeError("notice_period must be an int")
        if self.notice_period < 0:
            raise ValueError("notice_period must be non-negative")
        if self.cutoff_time is not None:
            _exact_time(self.cutoff_time, "cutoff_time")
        sender = OptionHolder(self.required_sender) if self.required_sender is not None else None
        if type(self.is_irrevocable) is not bool:
            raise TypeError("is_irrevocable must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "notice_type", notice_type)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(
            self, "anchor_reference", _text(self.anchor_reference, "anchor_reference")
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "required_sender", sender)
        object.__setattr__(
            self, "delivery_channel", _opt_text(self.delivery_channel, "delivery_channel")
        )
        object.__setattr__(self, "reference_id", _opt_text(self.reference_id, "reference_id"))


@dataclass(frozen=True, slots=True)
class NoticeTermsConvention:
    """Collection of contractual notice requirements and notice-date references."""

    rules: tuple[NoticeRule, ...] = ()
    first_notice_reference: str | None = None
    last_notice_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        rules = tuple(self.rules)
        if any(not isinstance(rule, NoticeRule) for rule in rules):
            raise TypeError("rules must contain NoticeRule instances")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "rules", rules)
        object.__setattr__(
            self,
            "first_notice_reference",
            _opt_text(self.first_notice_reference, "first_notice_reference"),
        )
        object.__setattr__(
            self,
            "last_notice_reference",
            _opt_text(self.last_notice_reference, "last_notice_reference"),
        )

    def rules_for(self, notice_type: NoticeType | str) -> tuple[NoticeRule, ...]:
        """Return all notice rules matching ``notice_type``."""
        target = NoticeType(notice_type)
        return tuple(rule for rule in self.rules if rule.notice_type is target)

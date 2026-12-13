"""Contractual delivery nomination and scheduling notice terms."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import PartyRole

__all__ = ["DeliveryNominationConvention"]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class DeliveryNominationConvention:
    """Required delivery nomination notice, cutoff, matching, and renomination rules."""

    notice_days: int = 0
    nominating_party: PartyRole | str = PartyRole.SELLER
    calendar_id: str | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    allow_renomination: bool = False
    renomination_notice_hours: int | None = None
    matching_required: bool = False
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _exact_int(self.notice_days, "notice_days")
        object.__setattr__(self, "nominating_party", PartyRole(self.nominating_party))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.cutoff_time is not None:
            if type(self.cutoff_time) is not time:
                raise TypeError("cutoff_time must be an exact time")
            if self.cutoff_time.tzinfo is not None:
                raise ValueError("cutoff_time must be a naive wall-clock time")
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        if type(self.allow_renomination) is not bool:
            raise TypeError("allow_renomination must be a bool")
        if self.renomination_notice_hours is not None:
            _exact_int(self.renomination_notice_hours, "renomination_notice_hours")
            if not self.allow_renomination:
                raise ValueError(
                    "renomination_notice_hours requires allow_renomination=True"
                )
        if type(self.matching_required) is not bool:
            raise TypeError("matching_required must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

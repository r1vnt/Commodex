"""Shared immutable helpers and resolution context for fixing infrastructure (Section 30)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .enums import PreliminaryAcceptancePolicy

__all__ = (
    "FixingResolutionContext",
)

_ZERO = Decimal("0")


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingResolutionContext:
    """Explicit point-in-time context governing contractual fixing resolution (never uses system clock)."""

    as_of: datetime | date
    preliminary_policy: PreliminaryAcceptancePolicy | str = PreliminaryAcceptancePolicy.ALLOW_FOR_PROVISIONAL
    allowed_sources: tuple[str, ...] = ()
    allow_substituted: bool = True
    require_published_before_as_of: bool = True
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if isinstance(self.as_of, datetime):
            object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        elif type(self.as_of) is date:
            pass
        else:
            raise TypeError("as_of must be an exact civil date or timezone-aware datetime")
        object.__setattr__(
            self,
            "preliminary_policy",
            self.preliminary_policy
            if isinstance(self.preliminary_policy, PreliminaryAcceptancePolicy)
            else PreliminaryAcceptancePolicy(str(self.preliminary_policy)),
        )
        object.__setattr__(self, "allowed_sources", tuple(_text(s, "allowed_source") for s in self.allowed_sources))
        if not isinstance(self.allow_substituted, bool):
            raise TypeError("allow_substituted must be a bool")
        if not isinstance(self.require_published_before_as_of, bool):
            raise TypeError("require_published_before_as_of must be a bool")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def as_of_date(self) -> date:
        return self.as_of.date() if isinstance(self.as_of, datetime) else self.as_of

    @property
    def as_of_datetime(self) -> datetime | None:
        return self.as_of if isinstance(self.as_of, datetime) else None

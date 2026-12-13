"""Contractual delivery location identifiers and facility/hub metadata."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import LocationType

__all__ = ["DeliveryLocation"]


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class DeliveryLocation:
    """Contractual identifier and classification for a physical delivery point or hub."""

    location_id: str
    location_type: LocationType | str = LocationType.HUB
    name: str | None = None
    country: str | None = None
    region: str | None = None
    operator_id: str | None = None
    timezone: str | None = None
    aliases: Iterable[str] = ()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        object.__setattr__(self, "location_type", LocationType(self.location_type))
        object.__setattr__(self, "name", _opt_text(self.name, "name"))
        object.__setattr__(self, "country", _opt_text(self.country, "country"))
        object.__setattr__(self, "region", _opt_text(self.region, "region"))
        object.__setattr__(self, "operator_id", _opt_text(self.operator_id, "operator_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        if isinstance(self.aliases, str):
            raise TypeError("aliases must be a collection of strings")
        object.__setattr__(
            self, "aliases", frozenset(_text(alias, "aliases") for alias in self.aliases)
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))

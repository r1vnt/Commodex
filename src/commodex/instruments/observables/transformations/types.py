"""Immutable shared types and provenance records for observable transformations (Section 32).

Every derived observation retains its original source observations and explicit
conversion assumptions in ``provenance``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow

__all__ = (
    "TransformationKind",
    "TransformationProvenance",
    "TransformableObservation",
)

_ZERO = Decimal("0")


class TransformationKind(StrEnum):
    """Supported observable transformation archetypes (Section 32.1)."""

    UNIT_CONVERSION = "unit_conversion"
    CURRENCY_CONVERSION = "currency_conversion"
    PRICE_SCALING = "price_scaling"
    SIGN = "sign"
    DIFFERENCE = "difference"
    RATIO = "ratio"
    RETURN = "return"
    REBASING = "rebasing"
    RATE_TO_QUANTITY = "rate_to_quantity"
    CUMULATIVE_TO_INCREMENTAL = "cumulative_to_incremental"
    INCREMENTAL_TO_CUMULATIVE = "incremental_to_cumulative"
    QUALITY_BASIS = "quality_basis"
    ENERGY_BASIS = "energy_basis"
    INTERVAL_CONVERSION = "interval_conversion"
    COMPOSITE = "composite"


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


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationProvenance:
    """Immutable provenance retaining original source observations and conversion assumptions."""

    transformation_kind: TransformationKind
    source_observation_ids: tuple[str, ...]
    source_observations: tuple[TransformableObservation, ...]
    assumptions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    core_engine_used: str | None = None
    prior_steps: tuple[TransformationProvenance, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "transformation_kind",
            self.transformation_kind
            if isinstance(self.transformation_kind, TransformationKind)
            else TransformationKind(str(self.transformation_kind)),
        )
        object.__setattr__(
            self,
            "source_observation_ids",
            tuple(_text(i, "source_observation_id") for i in self.source_observation_ids),
        )
        object.__setattr__(self, "source_observations", tuple(self.source_observations))
        object.__setattr__(self, "assumptions", _freeze_meta(self.assumptions))
        object.__setattr__(self, "core_engine_used", _opt_text(self.core_engine_used, "core_engine_used"))
        object.__setattr__(self, "prior_steps", tuple(self.prior_steps))


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformableObservation:
    """Immutable observation record usable as input or provenance-bearing derived output."""

    observation_id: str
    value: Decimal
    unit: str
    currency: str | None = None
    timestamp: datetime | None = None
    observation_date: date | None = None
    interval: ObservationWindow | None = None
    is_rate: bool = False
    is_additive: bool = True
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    provenance: TransformationProvenance | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "timestamp", _opt_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "observation_date", _opt_date(self.observation_date, "observation_date"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        if not isinstance(self.is_rate, bool):
            raise TypeError("is_rate must be a bool")
        if not isinstance(self.is_additive, bool):
            raise TypeError("is_additive must be a bool")
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        if self.provenance is not None and not isinstance(self.provenance, TransformationProvenance):
            raise TypeError("provenance must be a TransformationProvenance or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_derived(self) -> bool:
        return self.provenance is not None

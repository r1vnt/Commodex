"""Benchmark assessment methodology conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from decimal import Decimal

from .enums import BenchmarkAssessmentType, MethodologyType
from .identifiers import MethodologyId

__all__ = [
    "BenchmarkMethodologyConvention",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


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
class BenchmarkMethodologyConvention:
    """Contractual specification of a benchmark's assessment methodology."""

    methodology_id: MethodologyId | str
    methodology_type: MethodologyType = MethodologyType.CUSTOM
    assessment_type: BenchmarkAssessmentType = BenchmarkAssessmentType.OUTRIGHT
    pricing_window_start: time | None = None
    pricing_window_end: time | None = None
    timezone: str | None = None
    price_field: str = "mid"
    minimum_volume_threshold: Decimal | None = None
    version: str | None = None
    documentation_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.pricing_window_start is not None:
            _exact_time(self.pricing_window_start, "pricing_window_start")
        if self.pricing_window_end is not None:
            _exact_time(self.pricing_window_end, "pricing_window_end")
        min_vol = (
            _decimal(self.minimum_volume_threshold, "minimum_volume_threshold")
            if self.minimum_volume_threshold is not None
            else None
        )
        if min_vol is not None and min_vol < 0:
            raise ValueError("minimum_volume_threshold must be non-negative")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "methodology_id", MethodologyId.coerce(self.methodology_id))
        object.__setattr__(self, "methodology_type", MethodologyType(self.methodology_type))
        object.__setattr__(
            self, "assessment_type", BenchmarkAssessmentType(self.assessment_type)
        )
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "price_field", _text(self.price_field, "price_field"))
        object.__setattr__(self, "minimum_volume_threshold", min_vol)
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(
            self,
            "documentation_reference",
            _opt_text(self.documentation_reference, "documentation_reference"),
        )

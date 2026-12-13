"""Analytical measurement basis conventions for physical commodity quality."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import QualityMeasurementBasis

__all__ = ["QualityMeasurementBasisRule"]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class QualityMeasurementBasisRule:
    """Analytical basis and testing standard reference for quality measurements."""

    basis: QualityMeasurementBasis | str
    test_method_standard: str | None = None
    reference_conditions: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "basis", QualityMeasurementBasis(self.basis))
        object.__setattr__(
            self,
            "test_method_standard",
            _opt_text(self.test_method_standard, "test_method_standard"),
        )
        object.__setattr__(
            self,
            "reference_conditions",
            _opt_text(self.reference_conditions, "reference_conditions"),
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

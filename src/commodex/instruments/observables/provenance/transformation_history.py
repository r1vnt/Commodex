"""Append-only transformation history tracking unit, currency, scaling, and aggregation steps (Section 40)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import (
    _freeze_meta,
    _normalize_currency,
    _opt_text,
    _opt_utc,
    _stable_fingerprint,
)

__all__ = (
    "TransformationStep",
    "TransformationHistory",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationStep:
    """Single immutable transformation step applied to an observation or series."""

    step_id: str
    transformation_reference: str
    operation_name: str
    input_unit: str | None = None
    output_unit: str | None = None
    input_currency: str | None = None
    output_currency: str | None = None
    implementation_version: str | None = None
    executed_at: datetime | None = None
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "step_id", _text(self.step_id, "step_id"))
        object.__setattr__(self, "transformation_reference", _text(self.transformation_reference, "transformation_reference"))
        object.__setattr__(self, "operation_name", _text(self.operation_name, "operation_name"))
        object.__setattr__(self, "input_unit", _opt_text(self.input_unit, "input_unit"))
        object.__setattr__(self, "output_unit", _opt_text(self.output_unit, "output_unit"))
        object.__setattr__(self, "input_currency", _normalize_currency(self.input_currency, "input_currency"))
        object.__setattr__(self, "output_currency", _normalize_currency(self.output_currency, "output_currency"))
        object.__setattr__(self, "implementation_version", _opt_text(self.implementation_version, "implementation_version"))
        object.__setattr__(self, "executed_at", _opt_utc(self.executed_at, "executed_at"))
        object.__setattr__(self, "parameters", _freeze_meta(self.parameters))


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationHistory:
    """Ordered, append-only sequence of :class:`TransformationStep` records with SHA-256 fingerprint."""

    steps: tuple[TransformationStep, ...] = ()
    fingerprint: str = ""

    def __post_init__(self) -> None:
        items = tuple(self.steps)
        for st in items:
            if not isinstance(st, TransformationStep):
                raise TypeError("All steps must be TransformationStep instances")
        object.__setattr__(self, "steps", items)
        fp = _stable_fingerprint(
            {
                "steps": [
                    {
                        "step_id": s.step_id,
                        "transformation_reference": s.transformation_reference,
                        "operation_name": s.operation_name,
                        "input_unit": s.input_unit,
                        "output_unit": s.output_unit,
                        "input_currency": s.input_currency,
                        "output_currency": s.output_currency,
                        "implementation_version": s.implementation_version,
                        "parameters": dict(s.parameters),
                    }
                    for s in items
                ]
            }
        )
        object.__setattr__(self, "fingerprint", fp)

    def append(self, step: TransformationStep) -> TransformationHistory:
        if not isinstance(step, TransformationStep):
            raise TypeError("step must be a TransformationStep")
        return TransformationHistory(steps=self.steps + (step,))

    @property
    def transformation_references(self) -> tuple[str, ...]:
        return tuple(s.transformation_reference for s in self.steps)

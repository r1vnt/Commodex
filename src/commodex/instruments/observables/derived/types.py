"""Immutable core types, provenance, and deterministic fingerprinting for derived observables (Section 33)."""

from __future__ import annotations

import hashlib
import json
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

__all__ = (
    "DerivedObservableKind",
    "DerivedInputValue",
    "DerivedObservableDefinition",
    "DerivationProvenance",
    "DerivedObservation",
    "fingerprint_derivation",
)

_ZERO = Decimal("0")


class DerivedObservableKind(StrEnum):
    """Canonical archetypes of deterministically constructed derived observables (Section 33.1)."""

    MIDPOINT = "midpoint"
    SPREAD = "spread"
    CLEAN_SPARK_MARGIN = "clean_spark_margin"
    BASKET = "basket"
    WEIGHTED_AVERAGE = "weighted_average"
    DEGREE_DAYS = "degree_days"
    INVENTORY_BALANCE = "inventory_balance"
    IMBALANCE = "imbalance"
    PRODUCTION_EFFICIENCY = "production_efficiency"
    EMISSIONS_INTENSITY = "emissions_intensity"
    CONVERSION = "conversion"
    EXPRESSION = "expression"
    CUSTOM = "custom"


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


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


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
class DerivedInputValue:
    """Single resolved input observation consumed during derived observable evaluation."""

    observable_id: str
    value: Decimal
    unit: str
    currency: str | None = None
    revision: int = 0
    observation_id: str | None = None
    timestamp: datetime | None = None
    observation_date: date | None = None
    status: ObservationStatus | str = ObservationStatus.FINAL

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_id", _text(self.observable_id, "observable_id"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative integer")
        object.__setattr__(self, "observation_id", _opt_text(self.observation_id, "observation_id"))
        object.__setattr__(self, "timestamp", _opt_utc(self.timestamp, "timestamp"))
        object.__setattr__(self, "observation_date", _opt_date(self.observation_date, "observation_date"))
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedObservableDefinition:
    """Declarative specification of a derived observable, its dependencies, parameters, and formula/handler."""

    derived_id: str
    kind: DerivedObservableKind | str
    input_dependencies: tuple[str, ...]
    output_unit: str
    output_currency: str | None = None
    expression: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    implementation_name: str | None = None
    description: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "derived_id", _text(self.derived_id, "derived_id"))
        object.__setattr__(
            self,
            "kind",
            self.kind if isinstance(self.kind, DerivedObservableKind) else DerivedObservableKind(str(self.kind)),
        )
        deps = tuple(_text(d, "input_dependency") for d in self.input_dependencies)
        if not deps:
            raise ValueError("DerivedObservableDefinition requires at least one input_dependency")
        object.__setattr__(self, "input_dependencies", deps)
        object.__setattr__(self, "output_unit", _text(self.output_unit, "output_unit"))
        object.__setattr__(self, "output_currency", _normalize_currency(self.output_currency, "output_currency"))
        object.__setattr__(self, "expression", _opt_text(self.expression, "expression"))
        object.__setattr__(self, "parameters", _freeze_meta(self.parameters))
        object.__setattr__(self, "implementation_name", _opt_text(self.implementation_name, "implementation_name"))
        object.__setattr__(self, "description", _opt_text(self.description, "description"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivationProvenance:
    """Complete immutable provenance tracing every input, parameter, and formula for a derived observation."""

    derived_id: str
    kind: DerivedObservableKind
    inputs_used: Mapping[str, DerivedInputValue]
    parameters_used: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    expression_or_formula: str | None = None
    dependency_order: tuple[str, ...] = ()
    fingerprint: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "derived_id", _text(self.derived_id, "derived_id"))
        object.__setattr__(
            self,
            "kind",
            self.kind if isinstance(self.kind, DerivedObservableKind) else DerivedObservableKind(str(self.kind)),
        )
        frozen_inputs = MappingProxyType(dict(sorted(self.inputs_used.items())))
        object.__setattr__(self, "inputs_used", frozen_inputs)
        frozen_params = _freeze_meta(self.parameters_used)
        object.__setattr__(self, "parameters_used", frozen_params)
        object.__setattr__(self, "expression_or_formula", _opt_text(self.expression_or_formula, "expression_or_formula"))
        object.__setattr__(self, "dependency_order", tuple(self.dependency_order))
        fp = self.fingerprint or fingerprint_derivation(
            derived_id=self.derived_id,
            kind=self.kind,
            inputs_used=frozen_inputs,
            parameters_used=frozen_params,
            expression_or_formula=self.expression_or_formula,
        )
        object.__setattr__(self, "fingerprint", fp)


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedObservation:
    """Immutable deterministically calculated derived observation with full provenance."""

    observation_id: str
    derived_id: str
    value: Decimal
    unit: str
    currency: str | None = None
    as_of_date: date | None = None
    timestamp: datetime | None = None
    origin: ObservationOrigin = ObservationOrigin.CALCULATED
    status: ObservationStatus = ObservationStatus.FINAL
    provenance: DerivationProvenance
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "derived_id", _text(self.derived_id, "derived_id"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "timestamp", _opt_utc(self.timestamp, "timestamp"))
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
        if not isinstance(self.provenance, DerivationProvenance):
            raise TypeError("provenance must be a DerivationProvenance")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def fingerprint_derivation(
    *,
    derived_id: str,
    kind: DerivedObservableKind | str,
    inputs_used: Mapping[str, DerivedInputValue],
    parameters_used: Mapping[str, Any] = (),  # type: ignore[assignment]
    expression_or_formula: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 hex digest over definition, inputs, revisions, and parameters."""
    k = kind.value if isinstance(kind, DerivedObservableKind) else str(kind)
    params_dict = dict(parameters_used) if isinstance(parameters_used, Mapping) else {}
    payload = {
        "derived_id": derived_id,
        "kind": k,
        "expression": expression_or_formula,
        "inputs": {
            name: {
                "observable_id": inp.observable_id,
                "value": str(inp.value),
                "unit": inp.unit,
                "currency": inp.currency,
                "revision": inp.revision,
                "observation_id": inp.observation_id,
            }
            for name, inp in sorted(inputs_used.items())
        },
        "parameters": {str(pk): str(pv) for pk, pv in sorted(params_dict.items())},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

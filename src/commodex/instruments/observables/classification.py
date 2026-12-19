"""Attribute-driven multi-dimensional classification for Commodex observables (Section 5).

Classifies observable definitions, observation records, references, and
identifiers along independent orthogonal axes (domain, observable type, value
type, frequency, precision, perspective, origin, publication status,
availability, quality status, commodity, location, grade, methodology, unit,
currency) without collapsing attributes into a single hierarchy or class name.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .enums import (
    ObservableType,
    ObservationAvailability,
    ObservationFrequency,
    ObservationOrigin,
    ObservationPerspective,
    ObservationPrecision,
    ObservationQualityStatus,
    ObservationStatus,
    ObservationValueType,
)
from .identifiers import parse_observable_id
from .types import (
    ObservableDefinition,
    ObservableId,
    ObservableReference,
    Observation,
    ObservationReference,
)

__all__ = (
    "ObservableDomain",
    "ObservableClassification",
    "ObservableClassificationCriteria",
    "classify_observable",
    "matches_observable_classification",
)


class ObservableDomain(StrEnum):
    """High-level economic domain of a commodity observable."""

    MARKET = "market"
    PHYSICAL = "physical"
    OPERATIONAL = "operational"
    WEATHER_ENVIRONMENTAL = "weather_environmental"
    DERIVED = "derived"
    CUSTOM = "custom"


_MARKET_TYPES: frozenset[ObservableType] = frozenset(
    {
        ObservableType.PRICE,
        ObservableType.BENCHMARK,
        ObservableType.MARKET_QUOTE,
        ObservableType.INDEX,
        ObservableType.SPREAD,
        ObservableType.INTEREST_RATE,
        ObservableType.FX_RATE,
        ObservableType.VOLATILITY,
        ObservableType.RETURN,
        ObservableType.CORRELATION,
        ObservableType.SETTLEMENT_PRICE,
        ObservableType.RATE,
    }
)

_PHYSICAL_TYPES: frozenset[ObservableType] = frozenset(
    {
        ObservableType.QUANTITY,
        ObservableType.FLOW,
        ObservableType.QUALITY,
        ObservableType.PRODUCTION,
        ObservableType.INVENTORY,
    }
)

_OPERATIONAL_TYPES: frozenset[ObservableType] = frozenset(
    {
        ObservableType.CAPACITY,
        ObservableType.LOGISTICS,
        ObservableType.OPERATIONAL,
        ObservableType.EVENT,
    }
)

_WEATHER_ENV_TYPES: frozenset[ObservableType] = frozenset(
    {
        ObservableType.WEATHER,
        ObservableType.ENVIRONMENTAL,
        ObservableType.ENTITLEMENT,
    }
)


def _infer_domain(observable_type: ObservableType) -> ObservableDomain:
    if observable_type in _MARKET_TYPES:
        return ObservableDomain.MARKET
    if observable_type in _PHYSICAL_TYPES:
        return ObservableDomain.PHYSICAL
    if observable_type in _OPERATIONAL_TYPES:
        return ObservableDomain.OPERATIONAL
    if observable_type in _WEATHER_ENV_TYPES:
        return ObservableDomain.WEATHER_ENVIRONMENTAL
    if observable_type is ObservableType.DERIVED:
        return ObservableDomain.DERIVED
    return ObservableDomain.CUSTOM


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableClassification:
    """Orthogonal multi-dimensional classification profile of an observable or observation."""

    observable_type: ObservableType
    domain: ObservableDomain
    value_type: ObservationValueType | None = None
    frequency: ObservationFrequency | None = None
    precision: ObservationPrecision | None = None
    perspective: ObservationPerspective | None = None
    origin: ObservationOrigin | None = None
    status: ObservationStatus | None = None
    availability: ObservationAvailability | None = None
    quality_status: ObservationQualityStatus | None = None
    commodity_id: str | None = None
    location_id: str | None = None
    grade_id: str | None = None
    methodology_id: str | None = None
    currency: str | None = None
    unit: str | None = None
    is_derived: bool = False
    is_benchmark: bool = False
    is_market_data: bool = False
    is_physical_measurement: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservableClassificationCriteria:
    """Declarative multi-dimensional filter predicate for matching observables."""

    observable_type: ObservableType | str | Iterable[ObservableType | str] | None = None
    domain: ObservableDomain | str | Iterable[ObservableDomain | str] | None = None
    value_type: ObservationValueType | str | Iterable[ObservationValueType | str] | None = None
    frequency: ObservationFrequency | str | Iterable[ObservationFrequency | str] | None = None
    precision: ObservationPrecision | str | Iterable[ObservationPrecision | str] | None = None
    perspective: ObservationPerspective | str | Iterable[ObservationPerspective | str] | None = None
    origin: ObservationOrigin | str | Iterable[ObservationOrigin | str] | None = None
    status: ObservationStatus | str | Iterable[ObservationStatus | str] | None = None
    availability: ObservationAvailability | str | Iterable[ObservationAvailability | str] | None = None
    quality_status: ObservationQualityStatus | str | Iterable[ObservationQualityStatus | str] | None = None
    commodity_id: str | Iterable[str] | None = None
    location_id: str | Iterable[str] | None = None
    grade_id: str | Iterable[str] | None = None
    methodology_id: str | Iterable[str] | None = None
    currency: str | Iterable[str] | None = None
    unit: str | Iterable[str] | None = None
    is_derived: bool | None = None
    is_benchmark: bool | None = None
    is_market_data: bool | None = None
    is_physical_measurement: bool | None = None


def classify_observable(
    target: (
        ObservableClassification
        | ObservableDefinition
        | Observation
        | ObservableReference
        | ObservationReference
        | ObservableId
        | str
    ),
) -> ObservableClassification:
    """Classify an observable definition, observation record, reference, or ID by its attributes (Section 5.3)."""
    if isinstance(target, ObservableClassification):
        return target

    if isinstance(target, ObservableDefinition):
        ot = target.observable_type
        domain = _infer_domain(ot)
        return ObservableClassification(
            observable_type=ot,
            domain=domain,
            value_type=target.value_type,
            frequency=target.observation_frequency,
            commodity_id=str(target.commodity_reference.commodity_id) if target.commodity_reference is not None else None,
            location_id=str(target.location_reference.location_id) if target.location_reference is not None else None,
            grade_id=str(target.grade_reference.grade_id) if target.grade_reference is not None else None,
            methodology_id=target.methodology_reference,
            currency=target.currency,
            unit=target.unit,
            is_derived=ot is ObservableType.DERIVED or bool(target.dependencies),
            is_benchmark=ot is ObservableType.BENCHMARK or target.methodology_reference is not None,
            is_market_data=domain is ObservableDomain.MARKET,
            is_physical_measurement=domain is ObservableDomain.PHYSICAL,
        )

    if isinstance(target, Observation):
        ref = target.observable_reference
        parsed = parse_observable_id(ref.observation_id)
        ot = parsed.observable_type
        if ot is None:
            try:
                ot = ObservableType(ref.observation_type)
            except ValueError:
                ot = ObservableType.CUSTOM
        domain = _infer_domain(ot)
        return ObservableClassification(
            observable_type=ot,
            domain=domain,
            value_type=target.value.value_type if target.value is not None else None,
            precision=target.observation_key.precision,
            perspective=target.perspective,
            origin=target.origin,
            status=target.status,
            availability=target.availability,
            quality_status=target.quality.status if target.quality is not None else None,
            currency=(target.value.currency if target.value is not None else None) or ref.currency,
            unit=(target.value.unit if target.value is not None else None) or ref.unit,
            is_derived=ot is ObservableType.DERIVED or target.origin is ObservationOrigin.CALCULATED,
            is_benchmark=ot is ObservableType.BENCHMARK or ref.benchmark_id is not None,
            is_market_data=domain is ObservableDomain.MARKET,
            is_physical_measurement=domain is ObservableDomain.PHYSICAL,
        )

    if isinstance(target, (ObservableReference, ObservationReference)):
        parsed = parse_observable_id(target.observation_id)
        ot = parsed.observable_type
        if ot is None:
            try:
                ot = ObservableType(target.observation_type)
            except ValueError:
                ot = ObservableType.CUSTOM
        domain = _infer_domain(ot)
        return ObservableClassification(
            observable_type=ot,
            domain=domain,
            currency=target.currency,
            unit=target.unit,
            is_derived=ot is ObservableType.DERIVED,
            is_benchmark=ot is ObservableType.BENCHMARK or target.benchmark_id is not None,
            is_market_data=domain is ObservableDomain.MARKET,
            is_physical_measurement=domain is ObservableDomain.PHYSICAL,
        )

    if isinstance(target, str):
        parsed = parse_observable_id(target)
        ot = parsed.observable_type or ObservableType.CUSTOM
        domain = _infer_domain(ot)
        return ObservableClassification(
            observable_type=ot,
            domain=domain,
            is_derived=ot is ObservableType.DERIVED,
            is_benchmark=ot is ObservableType.BENCHMARK,
            is_market_data=domain is ObservableDomain.MARKET,
            is_physical_measurement=domain is ObservableDomain.PHYSICAL,
        )

    raise TypeError(f"Unsupported target for classify_observable: {type(target).__name__}")


def _matches_value(actual: Any, expected: Any, *, case_insensitive: bool = False) -> bool:
    if expected is None:
        return True
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, (str, StrEnum)):
        if actual is None:
            return False
        a_str = actual.value if isinstance(actual, StrEnum) else str(actual)
        e_str = expected.value if isinstance(expected, StrEnum) else str(expected)
        return a_str.lower() == e_str.lower() if case_insensitive else a_str == e_str
    if isinstance(expected, Iterable):
        return any(_matches_value(actual, item, case_insensitive=case_insensitive) for item in expected)
    return actual == expected


def matches_observable_classification(
    target: (
        ObservableClassification
        | ObservableDefinition
        | Observation
        | ObservableReference
        | ObservationReference
        | ObservableId
        | str
    ),
    criteria: ObservableClassificationCriteria | ObservableClassification | Mapping[str, Any],
) -> bool:
    """Return ``True`` if the observable matches all specified multi-dimensional criteria (Section 5.3)."""
    profile = classify_observable(target)

    if isinstance(criteria, ObservableClassification):
        crit_map: dict[str, Any] = {
            k: getattr(criteria, k)
            for k in (
                "observable_type",
                "domain",
                "value_type",
                "frequency",
                "precision",
                "perspective",
                "origin",
                "status",
                "availability",
                "quality_status",
                "commodity_id",
                "location_id",
                "grade_id",
                "methodology_id",
                "currency",
                "unit",
            )
            if getattr(criteria, k) is not None
        }
    elif isinstance(criteria, ObservableClassificationCriteria):
        crit_map = {
            k: getattr(criteria, k)
            for k in (
                "observable_type",
                "domain",
                "value_type",
                "frequency",
                "precision",
                "perspective",
                "origin",
                "status",
                "availability",
                "quality_status",
                "commodity_id",
                "location_id",
                "grade_id",
                "methodology_id",
                "currency",
                "unit",
                "is_derived",
                "is_benchmark",
                "is_market_data",
                "is_physical_measurement",
            )
            if getattr(criteria, k) is not None
        }
    elif isinstance(criteria, Mapping):
        crit_map = dict(criteria)
    else:
        raise TypeError(
            "criteria must be an ObservableClassificationCriteria, ObservableClassification, or Mapping"
        )

    for field_name, expected in crit_map.items():
        if expected is None:
            continue
        if not hasattr(profile, field_name):
            raise ValueError(f"Unknown classification criterion field: {field_name!r}")
        actual = getattr(profile, field_name)
        ci = field_name in {
            "observable_type",
            "domain",
            "value_type",
            "frequency",
            "precision",
            "perspective",
            "origin",
            "status",
            "availability",
            "quality_status",
            "currency",
        }
        if not _matches_value(actual, expected, case_insensitive=ci):
            return False
    return True

"""Core benchmark convention types supporting arbitrary user-defined benchmarks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import ConventionFamily
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .averaging import BenchmarkAveragingConvention
from .cessation import BenchmarkCessationPolicy
from .corrections import BenchmarkCorrectionPolicy
from .fallback import BenchmarkFallbackPolicy
from .identifiers import BenchmarkId, BenchmarkIdentifierSet, MethodologyId, ProviderId
from .methodology import BenchmarkMethodologyConvention
from .publication import BenchmarkPublicationConvention
from .reference import BenchmarkReference
from .substitution import BenchmarkSubstitutionRule

__all__ = [
    "BenchmarkContext",
    "BenchmarkConvention",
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


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class BenchmarkContext:
    """Contextual inputs for resolving benchmark conventions."""

    benchmark_id: BenchmarkId | str | None = None
    provider_id: ProviderId | str | None = None
    commodity_id: str | None = None
    location_id: str | None = None
    currency: str | None = None
    as_of: date | datetime | UTCTimestamp | None = None
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.benchmark_id is not None:
            object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        if self.provider_id is not None:
            object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        object.__setattr__(self, "commodity_id", _opt_text(self.commodity_id, "commodity_id"))
        object.__setattr__(self, "location_id", _opt_text(self.location_id, "location_id"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        if self.as_of is not None:
            if isinstance(self.as_of, UTCTimestamp) or type(self.as_of) is date:
                pass
            elif type(self.as_of) is datetime:
                object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))
            else:
                raise TypeError("as_of must be date, timezone-aware datetime, or UTCTimestamp")
        object.__setattr__(self, "attributes", _freeze(self.attributes))

    def to_convention_context(self) -> ConventionContext:
        effective_date: date | None = None
        as_of_dt: datetime | None = None
        if isinstance(self.as_of, UTCTimestamp):
            as_of_dt = self.as_of.value
            effective_date = self.as_of.value.date()
        elif type(self.as_of) is date:
            effective_date = self.as_of
        spec: dict[str, object] = dict(self.attributes)
        if self.benchmark_id is not None:
            spec["benchmark_id"] = str(self.benchmark_id)
        if self.provider_id is not None:
            spec["provider_id"] = str(self.provider_id)
        return ConventionContext(
            commodity_id=self.commodity_id,
            location_id=self.location_id,
            currency=self.currency,
            effective_date=effective_date,
            as_of=as_of_dt,
            contract_spec=spec,
        )


@dataclass(frozen=True, slots=True)
class BenchmarkConvention:
    """Contractual interpretation of a user-defined commodity benchmark series.

    Acts as a data-provider socket rather than bundling commercial benchmark series:
    callers supply arbitrary ``benchmark_id``, ``provider_id``, and ``methodology_id``
    values alongside calendar references and contractual policies.
    """

    benchmark_id: BenchmarkId | str
    provider_id: ProviderId | str
    methodology_id: MethodologyId | str
    commodity_id: str
    quotation_unit: str
    quotation_currency: str
    assessment_calendar_id: str
    publication_calendar_id: str
    correction_policy: BenchmarkCorrectionPolicy
    fallback_policy: BenchmarkFallbackPolicy
    cessation_policy: BenchmarkCessationPolicy
    grade_id: str | None = None
    location_id: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    version: ConventionVersion | str = "1"
    methodology: BenchmarkMethodologyConvention | None = None
    averaging: BenchmarkAveragingConvention | None = None
    publication: BenchmarkPublicationConvention | None = None
    substitutions: tuple[BenchmarkSubstitutionRule, ...] = ()
    identifiers: BenchmarkIdentifierSet | None = None
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        object.__setattr__(self, "methodology_id", MethodologyId.coerce(self.methodology_id))
        object.__setattr__(self, "commodity_id", _text(self.commodity_id, "commodity_id"))
        object.__setattr__(self, "grade_id", _opt_text(self.grade_id, "grade_id"))
        object.__setattr__(self, "location_id", _opt_text(self.location_id, "location_id"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(
            self, "quotation_currency", _text(self.quotation_currency, "quotation_currency").upper()
        )
        object.__setattr__(
            self,
            "assessment_calendar_id",
            _text(self.assessment_calendar_id, "assessment_calendar_id"),
        )
        object.__setattr__(
            self,
            "publication_calendar_id",
            _text(self.publication_calendar_id, "publication_calendar_id"),
        )
        if not isinstance(self.correction_policy, BenchmarkCorrectionPolicy):
            raise TypeError("correction_policy must be a BenchmarkCorrectionPolicy")
        if not isinstance(self.fallback_policy, BenchmarkFallbackPolicy):
            raise TypeError("fallback_policy must be a BenchmarkFallbackPolicy")
        if not isinstance(self.cessation_policy, BenchmarkCessationPolicy):
            raise TypeError("cessation_policy must be a BenchmarkCessationPolicy")

        if self.effective_from is not None:
            _exact_date(self.effective_from, "effective_from")
        if self.effective_to is not None:
            _exact_date(self.effective_to, "effective_to")
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from > self.effective_to
        ):
            raise ValueError("effective_from must be <= effective_to")

        object.__setattr__(self, "version", ConventionVersion(self.version))

        if self.methodology is not None and not isinstance(
            self.methodology, BenchmarkMethodologyConvention
        ):
            raise TypeError("methodology must be a BenchmarkMethodologyConvention")
        if self.averaging is not None and not isinstance(
            self.averaging, BenchmarkAveragingConvention
        ):
            raise TypeError("averaging must be a BenchmarkAveragingConvention")
        if self.publication is not None and not isinstance(
            self.publication, BenchmarkPublicationConvention
        ):
            raise TypeError("publication must be a BenchmarkPublicationConvention")

        subs = tuple(self.substitutions)
        if any(not isinstance(s, BenchmarkSubstitutionRule) for s in subs):
            raise TypeError("substitutions must contain BenchmarkSubstitutionRule instances")
        object.__setattr__(self, "substitutions", subs)

        if self.identifiers is not None and not isinstance(
            self.identifiers, BenchmarkIdentifierSet
        ):
            raise TypeError("identifiers must be a BenchmarkIdentifierSet")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be a ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def convention_id(self) -> ConventionId:
        return ConventionId(str(self.benchmark_id))

    @property
    def family(self) -> ConventionFamily:
        return ConventionFamily.BENCHMARK

    @property
    def effective_period(self) -> EffectivePeriod:
        return EffectivePeriod(start=self.effective_from, end=self.effective_to)

    @property
    def reference(self) -> BenchmarkReference:
        return BenchmarkReference(
            benchmark_id=self.benchmark_id,
            provider_id=self.provider_id,
            methodology_id=self.methodology_id,
            version=self.version,
        )

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)

    def is_effective_on(self, as_of: date) -> bool:
        """Return True if ``as_of`` falls within ``[effective_from, effective_to]``."""
        d = _exact_date(as_of, "as_of")
        if self.effective_from is not None and d < self.effective_from:
            return False
        if self.effective_to is not None and d > self.effective_to:
            return False
        return True

"""Core composite contract convention types."""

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
from .contract_size import ContractSizeConvention
from .exercise_outcome import ExerciseOutcomeConvention
from .exercise_style import ExerciseStyleConvention
from .expiry_style import ExpiryTreatmentConvention
from .lifecycle_terms import ContractExtensionConvention, LifecycleTermsConvention
from .notice_terms import NoticeTermsConvention
from .optionality import ContractOptionalityConvention
from .termination import TerminationConvention

__all__ = [
    "ContractContext",
    "ContractConvention",
    "ContractReference",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class ContractReference:
    """Explicit identifier and optional version for a contract convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class ContractContext:
    """Contextual inputs for resolving or applying reusable contract conventions."""

    contract_id: str | None = None
    commodity: str | None = None
    venue: str | None = None
    calendar_id: str | None = None
    as_of: date | datetime | UTCTimestamp | None = None
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "contract_id", _opt_text(self.contract_id, "contract_id"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "venue", _opt_text(self.venue, "venue"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.as_of is not None:
            if isinstance(self.as_of, UTCTimestamp):
                pass
            elif type(self.as_of) is date:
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
        if self.contract_id is not None:
            spec["contract_id"] = self.contract_id
        return ConventionContext(
            commodity_id=self.commodity,
            exchange_id=self.venue,
            calendar_id=self.calendar_id,
            effective_date=effective_date,
            as_of=as_of_dt,
            contract_spec=spec,
        )


@dataclass(frozen=True, slots=True)
class ContractConvention:
    """Reusable bundle of contractual convention attributes (not a full instrument model)."""

    convention_id: ConventionId | str
    version: ConventionVersion | str = "1"
    contract_size: ContractSizeConvention | None = None
    expiry_style: ExpiryTreatmentConvention | None = None
    exercise_style: ExerciseStyleConvention | None = None
    exercise_outcome: ExerciseOutcomeConvention | None = None
    notice_terms: NoticeTermsConvention | None = None
    termination: TerminationConvention | None = None
    extension: ContractExtensionConvention | None = None
    optionality: ContractOptionalityConvention | None = None
    lifecycle: LifecycleTermsConvention | None = None
    effective_period: EffectivePeriod = field(default_factory=EffectivePeriod)
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))

        checks = (
            ("contract_size", ContractSizeConvention),
            ("expiry_style", ExpiryTreatmentConvention),
            ("exercise_style", ExerciseStyleConvention),
            ("exercise_outcome", ExerciseOutcomeConvention),
            ("notice_terms", NoticeTermsConvention),
            ("termination", TerminationConvention),
            ("extension", ContractExtensionConvention),
            ("optionality", ContractOptionalityConvention),
            ("lifecycle", LifecycleTermsConvention),
        )
        for attr, expected in checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected):
                raise TypeError(f"{attr} must be a {expected.__name__}")

        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be a ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def family(self) -> ConventionFamily:
        return ConventionFamily.CONTRACT

    @property
    def reference(self) -> ContractReference:
        return ContractReference(self.convention_id, self.version)

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)

    @property
    def effective_expiry(self) -> ExpiryTreatmentConvention | None:
        """Return expiry treatment from top-level field or embedded lifecycle bundle."""
        if self.expiry_style is not None:
            return self.expiry_style
        return self.lifecycle.expiry if self.lifecycle is not None else None

    @property
    def effective_termination(self) -> TerminationConvention | None:
        """Return termination convention from top-level field or embedded lifecycle bundle."""
        if self.termination is not None:
            return self.termination
        return self.lifecycle.termination if self.lifecycle is not None else None

    @property
    def effective_extension(self) -> ContractExtensionConvention | None:
        """Return extension convention from top-level field or embedded lifecycle bundle."""
        if self.extension is not None:
            return self.extension
        return self.lifecycle.extension if self.lifecycle is not None else None

    @property
    def effective_notice_terms(self) -> NoticeTermsConvention | None:
        """Return notice terms from top-level field or embedded lifecycle bundle."""
        if self.notice_terms is not None:
            return self.notice_terms
        return self.lifecycle.notice_terms if self.lifecycle is not None else None

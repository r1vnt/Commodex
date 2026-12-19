"""Immutable data structures for benchmark definitions, assessments, publications, and governance (Section 9)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import DeliveryPeriod, UTCTimestamp
from ....core.conventions.benchmarks.cessation import BenchmarkCessationPolicy
from ....core.conventions.benchmarks.corrections import BenchmarkCorrectionPolicy
from ....core.conventions.benchmarks.fallback import BenchmarkFallbackPolicy
from ....core.conventions.benchmarks.identifiers import BenchmarkId, MethodologyId, ProviderId
from ....core.conventions.benchmarks.substitution import BenchmarkSubstitutionRule
from ....core.conventions.types import EffectivePeriod
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from ..types import ObservationWindow
from .enums import (
    AssessmentDiscoveryBasis,
    BenchmarkAssessmentType,
    BenchmarkLifecycleStatus,
    BenchmarkSector,
    DeliveryBasis,
    FallbackAction,
    MethodologyType,
    PublicationStatus,
    CessationAction,
    CessationTrigger,
)

__all__ = (
    "BenchmarkMethodology",
    "BenchmarkDefinition",
    "BenchmarkObservation",
    "AssessmentRangeObservation",
    "PublicationRecord",
    "BenchmarkCorrectionRecord",
    "BenchmarkFallbackResolution",
    "BenchmarkCessationNotice",
    "BenchmarkSubstitutionRecord",
    "ProviderBenchmarkMapping",
)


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


def _exact_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkMethodology:
    """Versioned calculation methodology governing a benchmark series."""

    methodology_id: MethodologyId | str
    version: str
    methodology_type: MethodologyType | str = MethodologyType.MARKET_ON_CLOSE
    discovery_basis: AssessmentDiscoveryBasis | str = AssessmentDiscoveryBasis.HYBRID
    administrator: str | None = None
    effective_period: EffectivePeriod | None = None
    assessment_window_description: str | None = None
    minimum_transaction_count: int | None = None
    survey_panel_min_size: int | None = None
    formula_reference: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "methodology_id", MethodologyId.coerce(self.methodology_id))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "methodology_type", MethodologyType(str(self.methodology_type).strip().lower()))
        object.__setattr__(
            self,
            "discovery_basis",
            AssessmentDiscoveryBasis(str(self.discovery_basis).strip().lower()),
        )
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        object.__setattr__(
            self,
            "assessment_window_description",
            _opt_text(self.assessment_window_description, "assessment_window_description"),
        )
        for int_field in ("minimum_transaction_count", "survey_panel_min_size"):
            val = getattr(self, int_field)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    raise ValueError(f"{int_field} must be a non-negative int or None")
        object.__setattr__(self, "formula_reference", _opt_text(self.formula_reference, "formula_reference"))
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkDefinition:
    """External user-registered commodity benchmark specification covering all Section 9.2 attributes."""

    benchmark_id: BenchmarkId | str
    administrator: str
    provider_id: ProviderId | str
    methodology_version: str
    commodity: str
    quotation_currency: str
    quotation_unit: str
    sector: BenchmarkSector | str = BenchmarkSector.CUSTOM
    methodology_id: MethodologyId | str | None = None
    methodology: BenchmarkMethodology | None = None
    grade: str | None = None
    location: str | None = None
    delivery_basis: DeliveryBasis | str | None = None
    assessment_window: str | None = None
    publication_calendar: str | None = None
    delivery_period: DeliveryPeriod | str | None = None
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.OUTRIGHT
    discovery_basis: AssessmentDiscoveryBasis | str = AssessmentDiscoveryBasis.HYBRID
    correction_policy: BenchmarkCorrectionPolicy | None = None
    fallback_reference: BenchmarkId | str | None = None
    fallback_policy: BenchmarkFallbackPolicy | None = None
    cessation_policy: BenchmarkCessationPolicy | None = None
    effective_period: EffectivePeriod | None = None
    lifecycle_status: BenchmarkLifecycleStatus | str = BenchmarkLifecycleStatus.ACTIVE
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "administrator", _text(self.administrator, "administrator"))
        object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        object.__setattr__(self, "methodology_version", _text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "quotation_currency", _text(self.quotation_currency, "quotation_currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "sector", BenchmarkSector(str(self.sector).strip().lower()))
        if self.methodology_id is not None:
            object.__setattr__(self, "methodology_id", MethodologyId.coerce(self.methodology_id))
        if self.methodology is not None and not isinstance(self.methodology, BenchmarkMethodology):
            raise TypeError("methodology must be a BenchmarkMethodology or None")
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        if self.delivery_basis is not None:
            object.__setattr__(self, "delivery_basis", DeliveryBasis(str(self.delivery_basis).strip().lower()))
        object.__setattr__(self, "assessment_window", _opt_text(self.assessment_window, "assessment_window"))
        object.__setattr__(self, "publication_calendar", _opt_text(self.publication_calendar, "publication_calendar"))
        if self.delivery_period is not None and not isinstance(self.delivery_period, (DeliveryPeriod, str)):
            raise TypeError("delivery_period must be a DeliveryPeriod, string tenor label, or None")
        if isinstance(self.delivery_period, str):
            object.__setattr__(self, "delivery_period", _text(self.delivery_period, "delivery_period"))
        object.__setattr__(
            self,
            "assessment_type",
            BenchmarkAssessmentType(str(self.assessment_type).strip().lower()),
        )
        object.__setattr__(
            self,
            "discovery_basis",
            AssessmentDiscoveryBasis(str(self.discovery_basis).strip().lower()),
        )
        if self.correction_policy is not None and not isinstance(self.correction_policy, BenchmarkCorrectionPolicy):
            raise TypeError("correction_policy must be a BenchmarkCorrectionPolicy or None")
        if self.fallback_reference is not None:
            object.__setattr__(self, "fallback_reference", BenchmarkId.coerce(self.fallback_reference))
        if self.fallback_policy is not None and not isinstance(self.fallback_policy, BenchmarkFallbackPolicy):
            raise TypeError("fallback_policy must be a BenchmarkFallbackPolicy or None")
        if self.cessation_policy is not None and not isinstance(self.cessation_policy, BenchmarkCessationPolicy):
            raise TypeError("cessation_policy must be a BenchmarkCessationPolicy or None")
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        object.__setattr__(
            self,
            "lifecycle_status",
            BenchmarkLifecycleStatus(str(self.lifecycle_status).strip().lower()),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    def is_effective_on(self, as_of_date: date) -> bool:
        _exact_date(as_of_date, "as_of_date")
        if self.effective_period is None:
            return True
        if self.effective_period.start is not None and as_of_date < self.effective_period.start:
            return False
        if self.effective_period.end is not None and as_of_date > self.effective_period.end:
            return False
        return True


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkObservation:
    """Single published or observed commodity benchmark assessment."""

    benchmark_id: BenchmarkId | str
    reference_date: date
    value: Decimal
    currency: str
    quotation_unit: str
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.OUTRIGHT
    discovery_basis: AssessmentDiscoveryBasis | str = AssessmentDiscoveryBasis.HYBRID
    status: ObservationStatus | str = ObservationStatus.FINAL
    publication_status: PublicationStatus | str = PublicationStatus.PUBLISHED
    methodology_version: str | None = None
    administrator: str | None = None
    provider_id: ProviderId | str | None = None
    delivery_basis: DeliveryBasis | str | None = None
    delivery_period: DeliveryPeriod | str | None = None
    location: str | None = None
    grade: str | None = None
    basis_benchmark_id: BenchmarkId | str | None = None
    assessment_window: ObservationWindow | None = None
    low: Decimal | None = None
    high: Decimal | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    revised_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(
            self,
            "assessment_type",
            BenchmarkAssessmentType(str(self.assessment_type).strip().lower()),
        )
        object.__setattr__(
            self,
            "discovery_basis",
            AssessmentDiscoveryBasis(str(self.discovery_basis).strip().lower()),
        )
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(
            self,
            "publication_status",
            PublicationStatus(str(self.publication_status).strip().lower()),
        )
        object.__setattr__(self, "methodology_version", _opt_text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "administrator", _opt_text(self.administrator, "administrator"))
        if self.provider_id is not None:
            object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        if self.delivery_basis is not None:
            object.__setattr__(self, "delivery_basis", DeliveryBasis(str(self.delivery_basis).strip().lower()))
        if self.delivery_period is not None and not isinstance(self.delivery_period, (DeliveryPeriod, str)):
            raise TypeError("delivery_period must be a DeliveryPeriod, string tenor label, or None")
        if isinstance(self.delivery_period, str):
            object.__setattr__(self, "delivery_period", _text(self.delivery_period, "delivery_period"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        if self.basis_benchmark_id is not None:
            object.__setattr__(self, "basis_benchmark_id", BenchmarkId.coerce(self.basis_benchmark_id))
        if self.assessment_window is not None and not isinstance(self.assessment_window, ObservationWindow):
            raise TypeError("assessment_window must be an ObservationWindow or None")
        if self.low is not None:
            object.__setattr__(self, "low", _exact_decimal(self.low, "low"))
        if self.high is not None:
            object.__setattr__(self, "high", _exact_decimal(self.high, "high"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        object.__setattr__(self, "revised_at", _opt_utc(self.revised_at, "revised_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class AssessmentRangeObservation:
    """Low / high / midpoint benchmark assessment range (preserves inverted inputs for explicit validation)."""

    benchmark_id: BenchmarkId | str
    reference_date: date
    low: Decimal
    high: Decimal
    midpoint: Decimal
    currency: str
    quotation_unit: str
    methodology_version: str | None = None
    published_at: datetime | None = None
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "low", _exact_decimal(self.low, "low"))
        object.__setattr__(self, "high", _exact_decimal(self.high, "high"))
        object.__setattr__(self, "midpoint", _exact_decimal(self.midpoint, "midpoint"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "methodology_version", _opt_text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_inverted(self) -> bool:
        return self.low > self.high

    @property
    def width(self) -> Decimal:
        return self.high - self.low


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationRecord:
    """Publication tracking record for a scheduled or released benchmark assessment."""

    benchmark_id: BenchmarkId | str
    reference_date: date
    status: PublicationStatus | str = PublicationStatus.PUBLISHED
    publication_calendar: str | None = None
    expected_publication_time: datetime | None = None
    actual_publication_time: datetime | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "reference_date", _exact_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "status", PublicationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "publication_calendar", _opt_text(self.publication_calendar, "publication_calendar"))
        object.__setattr__(
            self,
            "expected_publication_time",
            _opt_utc(self.expected_publication_time, "expected_publication_time"),
        )
        object.__setattr__(
            self,
            "actual_publication_time",
            _opt_utc(self.actual_publication_time, "actual_publication_time"),
        )
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    @property
    def delay_duration(self) -> timedelta | None:
        if self.expected_publication_time is None or self.actual_publication_time is None:
            return None
        delta = self.actual_publication_time - self.expected_publication_time
        return delta if delta > timedelta(0) else timedelta(0)


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkCorrectionRecord:
    """Audit trail of a benchmark correction evaluated under a contractual correction policy."""

    original_observation: BenchmarkObservation
    corrected_observation: BenchmarkObservation
    effective_observation: BenchmarkObservation
    days_since_publication: int
    price_delta: Decimal
    applied: bool
    generates_true_up: bool = False
    requires_bilateral_agreement: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkFallbackResolution:
    """Outcome of resolving a missing or disrupted benchmark observation via a fallback waterfall."""

    original_benchmark_id: BenchmarkId
    reference_date: date
    action_taken: FallbackAction
    resolved_value: Decimal | None
    substitute_benchmark_id: BenchmarkId | None = None
    source_observation_date: date | None = None
    spread_adjustment: Decimal = Decimal("0")
    step_priority: int = 1
    is_provisional: bool = False
    notes: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkCessationNotice:
    """Formal notice of permanent benchmark discontinuation or non-representativeness."""

    benchmark_id: BenchmarkId | str
    trigger: CessationTrigger | str
    announcement_date: date
    effective_cessation_date: date
    action: CessationAction | str = CessationAction.SUCCESSOR_BENCHMARK
    successor_benchmark_id: BenchmarkId | str | None = None
    administrator_notice_ref: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "trigger", CessationTrigger(str(self.trigger).strip().lower()))
        ann = _exact_date(self.announcement_date, "announcement_date")
        eff = _exact_date(self.effective_cessation_date, "effective_cessation_date")
        if eff < ann:
            raise ValueError("effective_cessation_date cannot precede announcement_date")
        object.__setattr__(self, "announcement_date", ann)
        object.__setattr__(self, "effective_cessation_date", eff)
        object.__setattr__(self, "action", CessationAction(str(self.action).strip().lower()))
        if self.successor_benchmark_id is not None:
            object.__setattr__(self, "successor_benchmark_id", BenchmarkId.coerce(self.successor_benchmark_id))
        object.__setattr__(
            self,
            "administrator_notice_ref",
            _opt_text(self.administrator_notice_ref, "administrator_notice_ref"),
        )
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkSubstitutionRecord:
    """Result of applying a contractual :class:`BenchmarkSubstitutionRule`."""

    rule: BenchmarkSubstitutionRule
    reference_date: date
    replacement_price: Decimal
    adjusted_price: Decimal
    unit_conversion_required: bool
    currency_conversion_required: bool
    requires_counterparty_consent: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderBenchmarkMapping:
    """User-registered mapping between an external provider symbol and a canonical :class:`BenchmarkId`."""

    provider_id: ProviderId | str
    external_symbol: str
    benchmark_id: BenchmarkId | str
    namespace: str = "default"
    effective_period: EffectivePeriod | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        object.__setattr__(self, "external_symbol", _text(self.external_symbol, "external_symbol"))
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        object.__setattr__(self, "namespace", _text(self.namespace, "namespace").lower())
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod or None")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

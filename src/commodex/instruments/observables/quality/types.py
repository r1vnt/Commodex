"""Immutable data structures for physical commodity quality and assay observables (Section 18)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from .enums import (
    AssayStage,
    CertificationStatus,
    CommodityQualitySector,
    DetectionLimitKind,
    DetectionStatus,
    InspectionStage,
    QualityAttributeCategory,
    QualityMeasurementBasis,
    QualityObservationStatus,
    SampleKind,
)

__all__ = (
    "DetectionLimit",
    "LaboratoryUncertainty",
    "QualityObservation",
    "SampleRecord",
    "AssayRecord",
    "CompositionObservation",
    "GradingObservation",
    "CertificationObservation",
    "InspectionRecord",
    "LaboratoryResultRecord",
    "QualityCorrectionRecord",
)

_ZERO = Decimal("0")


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


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class DetectionLimit:
    """Analytical detection or quantification boundary (LOD / LOQ / ULOQ)."""

    limit_value: Decimal
    unit: str
    limit_kind: DetectionLimitKind | str = DetectionLimitKind.METHOD_DETECTION_LIMIT
    method_reference: str | None = None

    def __post_init__(self) -> None:
        lv = _exact_decimal(self.limit_value, "limit_value")
        if lv <= _ZERO:
            raise ValueError("limit_value must be strictly positive")
        object.__setattr__(self, "limit_value", lv)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "limit_kind", DetectionLimitKind(str(self.limit_kind).strip().lower()))
        object.__setattr__(self, "method_reference", _opt_text(self.method_reference, "method_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class LaboratoryUncertainty:
    """Laboratory measurement uncertainty metadata (repeatability, reproducibility, expanded uncertainty)."""

    standard_uncertainty: Decimal
    unit: str
    coverage_factor: Decimal = Decimal("2")
    relative_uncertainty: Decimal | None = None
    repeatability: Decimal | None = None
    reproducibility: Decimal | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        su = _exact_decimal(self.standard_uncertainty, "standard_uncertainty")
        if su < _ZERO:
            raise ValueError("standard_uncertainty cannot be negative")
        object.__setattr__(self, "standard_uncertainty", su)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        k = _exact_decimal(self.coverage_factor, "coverage_factor")
        if k <= _ZERO:
            raise ValueError("coverage_factor must be strictly positive")
        object.__setattr__(self, "coverage_factor", k)
        for opt_field in ("relative_uncertainty", "repeatability", "reproducibility"):
            val = getattr(self, opt_field)
            if val is not None:
                d = _exact_decimal(val, opt_field)
                if d < _ZERO:
                    raise ValueError(f"{opt_field} cannot be negative")
                object.__setattr__(self, opt_field, d)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    @property
    def expanded_uncertainty(self) -> Decimal:
        return self.standard_uncertainty * self.coverage_factor


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityObservation:
    """Measured physical/chemical quality observation matching Section 18.2."""

    attribute_reference: str
    measured_value: Decimal | None
    measurement_unit: str
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.AS_RECEIVED
    sample_reference: str | None = None
    sample_location: str | None = None
    sampled_at: datetime | None = None
    tested_at: datetime | None = None
    reported_at: datetime | None = None
    laboratory_reference: str | None = None
    measurement_method_reference: str | None = None
    uncertainty: LaboratoryUncertainty | None = None
    detection_limit: DetectionLimit | None = None
    detection_status: DetectionStatus | str = DetectionStatus.QUANTIFIED
    status: QualityObservationStatus | str = QualityObservationStatus.FINAL
    commodity_sector: CommodityQualitySector | str | None = None
    attribute_category: QualityAttributeCategory | str = QualityAttributeCategory.CUSTOM
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "attribute_reference", _text(self.attribute_reference, "attribute_reference"))
        ds = DetectionStatus(str(self.detection_status).strip().lower())
        object.__setattr__(self, "detection_status", ds)
        if self.measured_value is not None:
            object.__setattr__(self, "measured_value", _exact_decimal(self.measured_value, "measured_value"))
        if ds is DetectionStatus.QUANTIFIED and self.measured_value is None:
            raise ValueError("QUANTIFIED QualityObservation requires a numeric measured_value")
        if ds in {
            DetectionStatus.BELOW_DETECTION_LIMIT,
            DetectionStatus.BELOW_QUANTIFICATION_LIMIT,
            DetectionStatus.ABOVE_QUANTIFICATION_LIMIT,
        }:
            if self.detection_limit is None:
                raise ValueError(f"detection_status={ds.value!r} requires an explicit DetectionLimit")
            if self.measured_value is not None:
                raise ValueError(
                    f"Censored result ({ds.value!r}) must set measured_value=None rather than an assumed numeric value "
                    "(never represent < LOD as exact zero)"
                )
        object.__setattr__(self, "measurement_unit", _text(self.measurement_unit, "measurement_unit"))
        object.__setattr__(
            self,
            "measurement_basis",
            QualityMeasurementBasis(str(self.measurement_basis).strip().lower()),
        )
        object.__setattr__(self, "sample_reference", _opt_text(self.sample_reference, "sample_reference"))
        object.__setattr__(self, "sample_location", _opt_text(self.sample_location, "sample_location"))
        object.__setattr__(self, "sampled_at", _opt_utc(self.sampled_at, "sampled_at"))
        object.__setattr__(self, "tested_at", _opt_utc(self.tested_at, "tested_at"))
        object.__setattr__(self, "reported_at", _opt_utc(self.reported_at, "reported_at"))
        object.__setattr__(self, "laboratory_reference", _opt_text(self.laboratory_reference, "laboratory_reference"))
        object.__setattr__(
            self,
            "measurement_method_reference",
            _opt_text(self.measurement_method_reference, "measurement_method_reference"),
        )
        if self.uncertainty is not None and not isinstance(self.uncertainty, LaboratoryUncertainty):
            raise TypeError("uncertainty must be a LaboratoryUncertainty or None")
        if self.detection_limit is not None and not isinstance(self.detection_limit, DetectionLimit):
            raise TypeError("detection_limit must be a DetectionLimit or None")
        object.__setattr__(self, "status", QualityObservationStatus(str(self.status).strip().lower()))
        if self.commodity_sector is not None:
            object.__setattr__(
                self, "commodity_sector", CommodityQualitySector(str(self.commodity_sector).strip().lower())
            )
        object.__setattr__(
            self, "attribute_category", QualityAttributeCategory(str(self.attribute_category).strip().lower())
        )
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_censored(self) -> bool:
        return self.detection_status is not DetectionStatus.QUANTIFIED

    @property
    def is_disputed(self) -> bool:
        return self.status in {QualityObservationStatus.DISPUTED, QualityObservationStatus.UMPIRE_PENDING}


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleRecord:
    """Sampling provenance record supporting single, split, umpire, and composite samples."""

    sample_id: str
    sample_kind: SampleKind | str = SampleKind.GRAB
    sample_location: str
    sampled_at: datetime
    lot_reference: str | None = None
    component_sample_ids: tuple[str, ...] = ()
    component_weights: Mapping[str, Decimal] = field(default_factory=dict)
    inspector_reference: str | None = None
    seal_number: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sample_id", _text(self.sample_id, "sample_id"))
        sk = SampleKind(str(self.sample_kind).strip().lower())
        object.__setattr__(self, "sample_kind", sk)
        object.__setattr__(self, "sample_location", _text(self.sample_location, "sample_location"))
        ts = _opt_utc(self.sampled_at, "sampled_at")
        if ts is None:
            raise ValueError("sampled_at is required")
        object.__setattr__(self, "sampled_at", ts)
        object.__setattr__(self, "lot_reference", _opt_text(self.lot_reference, "lot_reference"))
        comps = tuple(_text(c, "component_sample_id") for c in self.component_sample_ids)
        if sk in {SampleKind.COMPOSITE, SampleKind.TANK_COMPOSITE} and not comps:
            raise ValueError(f"{sk.value!r} sample requires at least one component_sample_id")
        object.__setattr__(self, "component_sample_ids", comps)
        weights = {str(k): _exact_decimal(v, f"component_weights[{k}]") for k, v in sorted(self.component_weights.items())}
        if any(w <= _ZERO for w in weights.values()):
            raise ValueError("component_weights must all be strictly positive")
        object.__setattr__(self, "component_weights", MappingProxyType(weights))
        object.__setattr__(self, "inspector_reference", _opt_text(self.inspector_reference, "inspector_reference"))
        object.__setattr__(self, "seal_number", _opt_text(self.seal_number, "seal_number"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class AssayRecord:
    """Preliminary, load-port, discharge-port, umpire, or final assay containing quality measurements."""

    assay_id: str
    assay_stage: AssayStage | str
    observations: tuple[QualityObservation, ...]
    commodity_sector: CommodityQualitySector | str | None = None
    sample_reference: str | None = None
    lot_reference: str | None = None
    laboratory_reference: str | None = None
    issued_at: datetime | None = None
    is_disputed: bool = False
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "assay_id", _text(self.assay_id, "assay_id"))
        object.__setattr__(self, "assay_stage", AssayStage(str(self.assay_stage).strip().lower()))
        obs_t = tuple(self.observations)
        if not obs_t:
            raise ValueError("AssayRecord requires at least one QualityObservation")
        if any(not isinstance(o, QualityObservation) for o in obs_t):
            raise TypeError("observations must contain QualityObservation instances")
        object.__setattr__(self, "observations", obs_t)
        if self.commodity_sector is not None:
            object.__setattr__(
                self, "commodity_sector", CommodityQualitySector(str(self.commodity_sector).strip().lower())
            )
        object.__setattr__(self, "sample_reference", _opt_text(self.sample_reference, "sample_reference"))
        object.__setattr__(self, "lot_reference", _opt_text(self.lot_reference, "lot_reference"))
        object.__setattr__(self, "laboratory_reference", _opt_text(self.laboratory_reference, "laboratory_reference"))
        object.__setattr__(self, "issued_at", _opt_utc(self.issued_at, "issued_at"))
        if type(self.is_disputed) is not bool:
            raise TypeError("is_disputed must be bool")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class CompositionObservation:
    """Multi-component chemical, gas, LNG, metal, or nutrient composition observation."""

    composition_id: str
    components: Mapping[str, Decimal]
    unit: str = "mol%"
    measurement_basis: QualityMeasurementBasis | str = QualityMeasurementBasis.DRY
    sample_reference: str | None = None
    laboratory_reference: str | None = None
    reported_at: datetime | None = None
    commodity_sector: CommodityQualitySector | str | None = None
    censored_components: Mapping[str, DetectionLimit] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "composition_id", _text(self.composition_id, "composition_id"))
        if not self.components:
            raise ValueError("components cannot be empty")
        clean_comp: dict[str, Decimal] = {}
        for k, v in sorted(self.components.items()):
            d = _exact_decimal(v, f"components[{k}]")
            if d < _ZERO:
                raise ValueError(f"Component {k!r} concentration cannot be negative")
            clean_comp[_text(str(k), "component_name")] = d
        object.__setattr__(self, "components", MappingProxyType(clean_comp))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self, "measurement_basis", QualityMeasurementBasis(str(self.measurement_basis).strip().lower())
        )
        object.__setattr__(self, "sample_reference", _opt_text(self.sample_reference, "sample_reference"))
        object.__setattr__(self, "laboratory_reference", _opt_text(self.laboratory_reference, "laboratory_reference"))
        object.__setattr__(self, "reported_at", _opt_utc(self.reported_at, "reported_at"))
        if self.commodity_sector is not None:
            object.__setattr__(
                self, "commodity_sector", CommodityQualitySector(str(self.commodity_sector).strip().lower())
            )
        cens = {
            _text(str(k), "censored_component"): v for k, v in sorted(self.censored_components.items())
        }
        if any(not isinstance(v, DetectionLimit) for v in cens.values()):
            raise TypeError("censored_components values must be DetectionLimit instances")
        object.__setattr__(self, "censored_components", MappingProxyType(cens))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def total_concentration(self) -> Decimal:
        return sum(self.components.values(), _ZERO)


@dataclass(frozen=True, slots=True, kw_only=True)
class GradingObservation:
    """Observed commercial grade and qualitative/quantitative grading attributes (coffee, cocoa, cotton, grains, metals)."""

    grading_id: str
    observed_grade: str
    commodity_sector: CommodityQualitySector | str
    grading_agency: str | None = None
    sample_reference: str | None = None
    origin_region: str | None = None
    defect_count: int | None = None
    graded_at: datetime | None = None
    attributes: Mapping[str, Any] = field(default_factory=dict)
    status: QualityObservationStatus | str = QualityObservationStatus.FINAL

    def __post_init__(self) -> None:
        object.__setattr__(self, "grading_id", _text(self.grading_id, "grading_id"))
        object.__setattr__(self, "observed_grade", _text(self.observed_grade, "observed_grade"))
        object.__setattr__(
            self, "commodity_sector", CommodityQualitySector(str(self.commodity_sector).strip().lower())
        )
        object.__setattr__(self, "grading_agency", _opt_text(self.grading_agency, "grading_agency"))
        object.__setattr__(self, "sample_reference", _opt_text(self.sample_reference, "sample_reference"))
        object.__setattr__(self, "origin_region", _opt_text(self.origin_region, "origin_region"))
        if self.defect_count is not None:
            if isinstance(self.defect_count, bool) or not isinstance(self.defect_count, int) or self.defect_count < 0:
                raise ValueError("defect_count must be a non-negative integer or None")
        object.__setattr__(self, "graded_at", _opt_utc(self.graded_at, "graded_at"))
        object.__setattr__(self, "attributes", _freeze_meta(self.attributes))
        object.__setattr__(self, "status", QualityObservationStatus(str(self.status).strip().lower()))


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificationObservation:
    """Observed third-party quality, origin, or sustainability certification status."""

    certificate_id: str
    scheme: str
    issuer: str
    certification_status: CertificationStatus | str = CertificationStatus.CERTIFIED
    lot_reference: str | None = None
    issued_at: datetime | None = None
    valid_until: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "certificate_id", _text(self.certificate_id, "certificate_id"))
        object.__setattr__(self, "scheme", _text(self.scheme, "scheme"))
        object.__setattr__(self, "issuer", _text(self.issuer, "issuer"))
        object.__setattr__(
            self,
            "certification_status",
            CertificationStatus(str(self.certification_status).strip().lower()),
        )
        object.__setattr__(self, "lot_reference", _opt_text(self.lot_reference, "lot_reference"))
        iss = _opt_utc(self.issued_at, "issued_at")
        vu = _opt_utc(self.valid_until, "valid_until")
        if iss is not None and vu is not None and vu < iss:
            raise ValueError("valid_until cannot precede issued_at")
        object.__setattr__(self, "issued_at", iss)
        object.__setattr__(self, "valid_until", vu)
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class InspectionRecord:
    """Independent surveyor / inspection provenance record."""

    inspection_id: str
    inspector_reference: str
    inspection_stage: InspectionStage | str
    location: str
    inspected_at: datetime
    lot_reference: str | None = None
    sample_ids: tuple[str, ...] = ()
    assay_ids: tuple[str, ...] = ()
    certificate_ids: tuple[str, ...] = ()
    remarks: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "inspection_id", _text(self.inspection_id, "inspection_id"))
        object.__setattr__(self, "inspector_reference", _text(self.inspector_reference, "inspector_reference"))
        object.__setattr__(self, "inspection_stage", InspectionStage(str(self.inspection_stage).strip().lower()))
        object.__setattr__(self, "location", _text(self.location, "location"))
        ts = _opt_utc(self.inspected_at, "inspected_at")
        if ts is None:
            raise ValueError("inspected_at is required")
        object.__setattr__(self, "inspected_at", ts)
        object.__setattr__(self, "lot_reference", _opt_text(self.lot_reference, "lot_reference"))
        object.__setattr__(self, "sample_ids", tuple(_text(s, "sample_id") for s in self.sample_ids))
        object.__setattr__(self, "assay_ids", tuple(_text(a, "assay_id") for a in self.assay_ids))
        object.__setattr__(self, "certificate_ids", tuple(_text(c, "certificate_id") for c in self.certificate_ids))
        if not isinstance(self.remarks, str):
            raise TypeError("remarks must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class LaboratoryResultRecord:
    """Formal laboratory report grouping one or more assays with accreditation and revision tracking."""

    report_id: str
    laboratory_reference: str
    assays: tuple[AssayRecord, ...]
    reported_at: datetime
    accreditation: str | None = None
    revision_number: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "report_id", _text(self.report_id, "report_id"))
        object.__setattr__(self, "laboratory_reference", _text(self.laboratory_reference, "laboratory_reference"))
        a_t = tuple(self.assays)
        if not a_t:
            raise ValueError("LaboratoryResultRecord requires at least one AssayRecord")
        if any(not isinstance(a, AssayRecord) for a in a_t):
            raise TypeError("assays must contain AssayRecord instances")
        object.__setattr__(self, "assays", a_t)
        ts = _opt_utc(self.reported_at, "reported_at")
        if ts is None:
            raise ValueError("reported_at is required")
        object.__setattr__(self, "reported_at", ts)
        object.__setattr__(self, "accreditation", _opt_text(self.accreditation, "accreditation"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityCorrectionRecord:
    """Audited restatement of a laboratory quality measurement."""

    original_observation: QualityObservation
    corrected_observation: QualityObservation
    delta: Decimal | None
    revised_at: datetime | None = None
    reason: str = ""
    laboratory_reference: str | None = None

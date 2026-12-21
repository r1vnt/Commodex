"""Immutable physical quantity observation models integrating Core Units (Section 16)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ....core.units.conversions import convert as convert_units
from ....core.units.reference_conditions import GasReferenceConditions, ReferenceConditions
from ....core.units.types import Quantity
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow

__all__ = (
    "QuantityStage",
    "QuantityProvenanceKind",
    "MeasurementBasis",
    "MeasurementMethod",
    "CalorificBasis",
    "MeasurementUncertainty",
    "QuantityReferenceConditions",
    "QuantityObservation",
    "QuantityCorrectionRecord",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class QuantityStage(StrEnum):
    """Commercial and operational lifecycle stage of a commodity quantity (Section 16.1)."""

    CONTRACTED = "contracted"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    NOMINAL = "nominal"
    NOMINATED = "nominated"
    CONFIRMED = "confirmed"
    SCHEDULED = "scheduled"
    METERED = "metered"
    ALLOCATED = "allocated"
    LOADED = "loaded"
    DISCHARGED = "discharged"
    DELIVERED = "delivered"
    INSPECTED = "inspected"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SETTLED = "settled"
    OUTSTANDING = "outstanding"
    PAYABLE = "payable"
    REMAINING = "remaining"
    LOST = "lost"


class QuantityProvenanceKind(StrEnum):
    """Distinguishes contractual terms from externally observed physical measurements (Section 16.1)."""

    CONTRACTUAL_TERM = "contractual_term"
    EXTERNAL_OBSERVED = "external_observed"
    DERIVED_RECONCILIATION = "derived_reconciliation"


class MeasurementBasis(StrEnum):
    """Physical basis under which a commodity quantity is reported."""

    GROSS = "gross"
    NET = "net"
    DRY = "dry"
    WET = "wet"
    AS_RECEIVED = "as_received"
    AIR_DRIED = "air_dried"
    DRY_ASH_FREE = "dry_ash_free"
    STANDARD_CONDITIONS = "standard_conditions"
    ACTUAL_CONDITIONS = "actual_conditions"
    ENERGY_EQUIVALENT = "energy_equivalent"
    MASS = "mass"
    COUNT = "count"
    CUSTOM = "custom"


class MeasurementMethod(StrEnum):
    """Measurement or reporting mechanism producing a quantity observation."""

    FISCAL_METER = "fiscal_meter"
    CUSTODY_TRANSFER_METER = "custody_transfer_meter"
    WEIGHBRIDGE = "weighbridge"
    DRAFT_SURVEY = "draft_survey"
    TANK_GAUGING = "tank_gauging"
    SCADA_TELEMETRY = "scada_telemetry"
    NOMINATION_SCHEDULE = "nomination_schedule"
    ALLOCATION_STATEMENT = "allocation_statement"
    INSPECTION_CERTIFICATE = "inspection_certificate"
    SURVEYOR_REPORT = "surveyor_report"
    ASSAY = "assay"
    BILL_OF_LADING = "bill_of_lading"
    DISCHARGE_MEASUREMENT = "discharge_measurement"
    WAREHOUSE_RECORD = "warehouse_record"
    REGISTRY_BALANCE = "registry_balance"
    ELECTRICITY_INTERVAL = "electricity_interval"
    GAS_ENERGY = "gas_energy"
    CONTRACTUAL_TERM = "contractual_term"
    CUSTOM = "custom"


class CalorificBasis(StrEnum):
    """Heating-value basis for energy-equivalent conversions."""

    GCV_HHV = "gcv_hhv"
    NCV_LHV = "ncv_lhv"
    NOT_APPLICABLE = "not_applicable"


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


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class MeasurementUncertainty:
    """Explicit measurement uncertainty metadata for physical quantity observations (Section 16.2)."""

    standard_uncertainty: Decimal
    unit: str
    relative_uncertainty: Decimal | None = None
    coverage_factor: Decimal = Decimal("2")
    confidence_level: Decimal | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        su = _exact_decimal(self.standard_uncertainty, "standard_uncertainty")
        if su < _ZERO:
            raise ValueError("standard_uncertainty cannot be negative")
        object.__setattr__(self, "standard_uncertainty", su)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.relative_uncertainty is not None:
            ru = _exact_decimal(self.relative_uncertainty, "relative_uncertainty")
            if ru < _ZERO:
                raise ValueError("relative_uncertainty cannot be negative")
            object.__setattr__(self, "relative_uncertainty", ru)
        k = _exact_decimal(self.coverage_factor, "coverage_factor")
        if k <= _ZERO:
            raise ValueError("coverage_factor must be positive")
        object.__setattr__(self, "coverage_factor", k)
        if self.confidence_level is not None:
            cl = _exact_decimal(self.confidence_level, "confidence_level")
            if cl <= _ZERO or cl >= _ONE:
                raise ValueError("confidence_level must lie strictly within (0, 1)")
            object.__setattr__(self, "confidence_level", cl)
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    @property
    def expanded_uncertainty(self) -> Decimal:
        return self.standard_uncertainty * self.coverage_factor


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityReferenceConditions:
    """Reference temperature, pressure, moisture, calorific, and compressibility conditions (Section 16.2)."""

    temperature: Decimal | None = None
    temperature_unit: str | None = None
    pressure: Decimal | None = None
    pressure_unit: str | None = None
    moisture_fraction: Decimal | None = None
    calorific_basis: CalorificBasis | str = CalorificBasis.NOT_APPLICABLE
    heating_value: Decimal | None = None
    heating_value_unit: str | None = None
    density: Decimal | None = None
    density_unit: str | None = None
    compressibility_factor: Decimal | None = None
    standard_id: str | None = None
    core_conditions: ReferenceConditions | GasReferenceConditions | None = None

    def __post_init__(self) -> None:
        if self.temperature is not None:
            object.__setattr__(self, "temperature", _exact_decimal(self.temperature, "temperature"))
            object.__setattr__(self, "temperature_unit", _text(self.temperature_unit or "degC", "temperature_unit"))
        else:
            object.__setattr__(self, "temperature_unit", _opt_text(self.temperature_unit, "temperature_unit"))
        if self.pressure is not None:
            p = _exact_decimal(self.pressure, "pressure")
            if p <= _ZERO:
                raise ValueError("Absolute reference pressure must be strictly positive")
            object.__setattr__(self, "pressure", p)
            object.__setattr__(self, "pressure_unit", _text(self.pressure_unit or "kPa", "pressure_unit"))
        else:
            object.__setattr__(self, "pressure_unit", _opt_text(self.pressure_unit, "pressure_unit"))
        if self.moisture_fraction is not None:
            mf = _exact_decimal(self.moisture_fraction, "moisture_fraction")
            if mf < _ZERO or mf >= _ONE:
                raise ValueError("moisture_fraction must satisfy 0 <= moisture_fraction < 1")
            object.__setattr__(self, "moisture_fraction", mf)
        object.__setattr__(self, "calorific_basis", CalorificBasis(str(self.calorific_basis).strip().lower()))
        if self.heating_value is not None:
            hv = _exact_decimal(self.heating_value, "heating_value")
            if hv <= _ZERO:
                raise ValueError("heating_value must be strictly positive")
            object.__setattr__(self, "heating_value", hv)
            object.__setattr__(self, "heating_value_unit", _text(self.heating_value_unit or "MJ/m^3", "heating_value_unit"))
        else:
            object.__setattr__(self, "heating_value_unit", _opt_text(self.heating_value_unit, "heating_value_unit"))
        if self.density is not None:
            d = _exact_decimal(self.density, "density")
            if d <= _ZERO:
                raise ValueError("density must be strictly positive")
            object.__setattr__(self, "density", d)
            object.__setattr__(self, "density_unit", _text(self.density_unit or "kg/m^3", "density_unit"))
        else:
            object.__setattr__(self, "density_unit", _opt_text(self.density_unit, "density_unit"))
        if self.compressibility_factor is not None:
            z = _exact_decimal(self.compressibility_factor, "compressibility_factor")
            if z <= _ZERO:
                raise ValueError("compressibility_factor must be strictly positive")
            object.__setattr__(self, "compressibility_factor", z)
        object.__setattr__(self, "standard_id", _opt_text(self.standard_id, "standard_id"))
        if self.core_conditions is not None and not isinstance(
            self.core_conditions, (ReferenceConditions, GasReferenceConditions)
        ):
            raise TypeError("core_conditions must be ReferenceConditions, GasReferenceConditions, or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityObservation:
    """Immutable physical or contractual commodity quantity observation (Section 16.2)."""

    quantity: Quantity
    quantity_stage: QuantityStage | str = QuantityStage.METERED
    provenance_kind: QuantityProvenanceKind | str = QuantityProvenanceKind.EXTERNAL_OBSERVED
    measurement_basis: MeasurementBasis | str = MeasurementBasis.NET
    measurement_method: MeasurementMethod | str = MeasurementMethod.FISCAL_METER
    measurement_interval: ObservationWindow | None = None
    reference_conditions: QuantityReferenceConditions | None = None
    measurement_uncertainty: MeasurementUncertainty | None = None
    source_reference: str | None = None
    observable_id: str | None = None
    commodity: str | None = None
    location: str | None = None
    reference_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.quantity, Quantity):
            raise TypeError("quantity must be a Core Units Quantity instance")
        if Decimal(str(self.quantity.magnitude)) < _ZERO and self.quantity_stage not in {
            QuantityStage.OUTSTANDING,
        }:
            raise ValueError(f"Physical quantity cannot be negative for stage {self.quantity_stage!r}")
        object.__setattr__(self, "quantity_stage", QuantityStage(str(self.quantity_stage).strip().lower()))
        object.__setattr__(
            self, "provenance_kind", QuantityProvenanceKind(str(self.provenance_kind).strip().lower())
        )
        object.__setattr__(self, "measurement_basis", MeasurementBasis(str(self.measurement_basis).strip().lower()))
        object.__setattr__(self, "measurement_method", MeasurementMethod(str(self.measurement_method).strip().lower()))
        if self.measurement_interval is not None and not isinstance(self.measurement_interval, ObservationWindow):
            raise TypeError("measurement_interval must be an ObservationWindow or None")
        if self.reference_conditions is not None and not isinstance(
            self.reference_conditions, QuantityReferenceConditions
        ):
            raise TypeError("reference_conditions must be a QuantityReferenceConditions or None")
        if self.measurement_uncertainty is not None and not isinstance(
            self.measurement_uncertainty, MeasurementUncertainty
        ):
            raise TypeError("measurement_uncertainty must be a MeasurementUncertainty or None")
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "observable_id", _opt_text(self.observable_id, "observable_id"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def value(self) -> Decimal:
        mag = self.quantity.magnitude
        return mag if isinstance(mag, Decimal) else Decimal(str(mag))

    @property
    def unit(self) -> str:
        return f"{self.quantity.units:~}" or str(self.quantity.units)

    def convert_unit(self, target_unit: str) -> QuantityObservation:
        """Convert this observation's quantity to ``target_unit`` via Core Units ``convert()``."""
        converted = convert_units(self.quantity, target_unit)
        return QuantityObservation(
            quantity=converted,
            quantity_stage=self.quantity_stage,
            provenance_kind=self.provenance_kind,
            measurement_basis=self.measurement_basis,
            measurement_method=self.measurement_method,
            measurement_interval=self.measurement_interval,
            reference_conditions=self.reference_conditions,
            measurement_uncertainty=self.measurement_uncertainty,
            source_reference=self.source_reference,
            observable_id=self.observable_id,
            commodity=self.commodity,
            location=self.location,
            reference_date=self.reference_date,
            observed_at=self.observed_at,
            published_at=self.published_at,
            origin=ObservationOrigin.CALCULATED,
            status=self.status,
            metadata={
                **dict(self.metadata),
                "converted_from_unit": self.unit,
                "original_value": str(self.value),
            },
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityCorrectionRecord:
    """Immutable audit record of a physical quantity measurement correction."""

    original_observation: QuantityObservation
    corrected_observation: QuantityObservation
    delta: Decimal
    unit: str
    revised_at: datetime | None = None
    reason: str = ""
    source_reference: str | None = None

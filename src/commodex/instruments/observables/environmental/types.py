"""Immutable shared types, vocabularies, and critical measurement context for environmental observables (Section 25).

Preserves all Section 25.2 measurement attributes (GHG type, scope, period, methodology,
emissions factor source, GWP basis, scheme, registry, verification status, physical activity basis).
Never hardcodes universal emissions factors.
"""

from __future__ import annotations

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
from ..types import ObservationWindow

__all__ = (
    "GreenhouseGasType",
    "EmissionsScope",
    "GwpBasis",
    "VerificationStatus",
    "EnvironmentalCategory",
    "CertificateKind",
    "CarbonCreditCategory",
    "RemovalMethod",
    "SustainabilityStatus",
    "ChainOfCustodyModel",
    "ComplianceStatus",
    "LifecycleBoundary",
    "EnvironmentalMeasurementContext",
    "EnvironmentalObservation",
)

_ZERO = Decimal("0")


class GreenhouseGasType(StrEnum):
    """Greenhouse gas species or multi-gas equivalent basis (Section 25.2)."""

    CO2 = "co2"
    CO2E = "co2e"
    CH4 = "ch4"
    N2O = "n2o"
    HFC = "hfc"
    PFC = "pfc"
    SF6 = "sf6"
    NF3 = "nf3"
    CUSTOM = "custom"


class EmissionsScope(StrEnum):
    """GHG accounting scope or physical emissions boundary (Section 25.2)."""

    SCOPE_1 = "scope_1"
    SCOPE_2_LOCATION = "scope_2_location"
    SCOPE_2_MARKET = "scope_2_market"
    SCOPE_3 = "scope_3"
    DIRECT_STACK = "direct_stack"
    WELL_TO_TANK = "well_to_tank"
    TANK_TO_WHEEL = "tank_to_wheel"
    WELL_TO_WHEEL = "well_to_wheel"
    WELL_TO_WAKE = "well_to_wake"
    CRADLE_TO_GATE = "cradle_to_gate"
    CRADLE_TO_GRAVE = "cradle_to_grave"
    CUSTOM = "custom"


class GwpBasis(StrEnum):
    """Global Warming Potential assessment report basis for CO2e reporting (Section 25.2)."""

    IPCC_SAR_100Y = "ipcc_sar_100y"
    IPCC_AR4_100Y = "ipcc_ar4_100y"
    IPCC_AR5_100Y = "ipcc_ar5_100y"
    IPCC_AR6_100Y = "ipcc_ar6_100y"
    IPCC_AR6_20Y = "ipcc_ar6_20y"
    NOT_APPLICABLE = "not_applicable"
    CUSTOM = "custom"


class VerificationStatus(StrEnum):
    """Third-party verification or assurance status (Section 25.2)."""

    UNVERIFIED = "unverified"
    SELF_DECLARED = "self_declared"
    PENDING_VERIFICATION = "pending_verification"
    LIMITED_ASSURANCE = "limited_assurance"
    REASONABLE_ASSURANCE = "reasonable_assurance"
    VERIFIED = "verified"
    QUALIFIED = "qualified"
    REJECTED = "rejected"
    REVOKED = "revoked"


class EnvironmentalCategory(StrEnum):
    """High-level environmental observable categories (Section 25.1)."""

    EMISSIONS = "emissions"
    EMISSIONS_INTENSITY = "emissions_intensity"
    EMISSIONS_FACTOR = "emissions_factor"
    CARBON_PRICE = "carbon_price"
    ALLOWANCE_BALANCE = "allowance_balance"
    RENEWABLE_GENERATION = "renewable_generation"
    CERTIFICATE_ISSUANCE = "certificate_issuance"
    CARBON_CREDIT_ISSUANCE = "carbon_credit_issuance"
    SUSTAINABILITY = "sustainability"
    LIFECYCLE_EMISSIONS = "lifecycle_emissions"
    CARBON_REMOVAL = "carbon_removal"
    VERIFICATION = "verification"
    COMPLIANCE = "compliance"
    RETIREMENT = "retirement"
    SURRENDER = "surrender"
    CUSTOM = "custom"


class CertificateKind(StrEnum):
    """Energy attribute or environmental certificate classification."""

    GUARANTEE_OF_ORIGIN = "guarantee_of_origin"
    REC = "rec"
    I_REC = "i_rec"
    REGO = "rego"
    RIN = "rin"
    LCFS_CREDIT = "lcfs_credit"
    RTFC = "rtfc"
    GREEN_GAS_CERTIFICATE = "green_gas_certificate"
    HYDROGEN_CERTIFICATE = "hydrogen_certificate"
    CUSTOM = "custom"


class CarbonCreditCategory(StrEnum):
    """High-level carbon credit mitigation type."""

    AVOIDANCE = "avoidance"
    REDUCTION = "reduction"
    REMOVAL = "removal"
    HYBRID = "hybrid"


class RemovalMethod(StrEnum):
    """Carbon dioxide removal (CDR) pathway classification."""

    DIRECT_AIR_CAPTURE = "direct_air_capture"
    BECCS = "beccs"
    BIOCHAR = "biochar"
    ENHANCED_WEATHERING = "enhanced_weathering"
    AFFORESTATION_REFORESTATION = "afforestation_reforestation"
    SOIL_CARBON = "soil_carbon"
    OCEAN_REMOVAL = "ocean_removal"
    MINERALISATION = "mineralisation"
    OTHER = "other"


class SustainabilityStatus(StrEnum):
    """Externally attested sustainability compliance status for physical commodities."""

    CERTIFIED = "certified"
    PROVISIONAL = "provisional"
    NON_COMPLIANT = "non_compliant"
    SUSPENDED = "suspended"
    EXPIRED = "expired"
    REVOKED = "revoked"
    UNASSESSED = "unassessed"


class ChainOfCustodyModel(StrEnum):
    """Physical/documentary sustainability chain-of-custody accounting model."""

    IDENTITY_PRESERVED = "identity_preserved"
    SEGREGATED = "segregated"
    MASS_BALANCE = "mass_balance"
    BOOK_AND_CLAIM = "book_and_claim"
    CUSTOM = "custom"


class ComplianceStatus(StrEnum):
    """Externally reported compliance status for an environmental obligation period."""

    COMPLIANT = "compliant"
    DEFICIT = "deficit"
    SURPLUS = "surplus"
    PENDING = "pending"
    UNDER_AUDIT = "under_audit"
    NON_COMPLIANT = "non_compliant"


class LifecycleBoundary(StrEnum):
    """System boundary for lifecycle assessment (LCA) emissions."""

    CRADLE_TO_GATE = "cradle_to_gate"
    CRADLE_TO_GRAVE = "cradle_to_grave"
    WELL_TO_TANK = "well_to_tank"
    WELL_TO_WHEEL = "well_to_wheel"
    WELL_TO_WAKE = "well_to_wake"
    GATE_TO_GATE = "gate_to_gate"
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


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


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


def _normalize_currency(code: str, name: str = "currency") -> str:
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalMeasurementContext:
    """Reusable container for all ten Section 25.2 critical environmental measurement attributes."""

    ghg_type: GreenhouseGasType | str | None = None
    measurement_scope: EmissionsScope | str | None = None
    measurement_period: ObservationWindow | None = None
    measurement_methodology: str | None = None
    emissions_factor_source: str | None = None
    gwp_basis: GwpBasis | str | None = None
    scheme_reference: str | None = None
    registry_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    physical_activity_basis: str | None = None

    def __post_init__(self) -> None:
        if self.ghg_type is not None:
            object.__setattr__(
                self,
                "ghg_type",
                self.ghg_type if isinstance(self.ghg_type, GreenhouseGasType) else GreenhouseGasType(str(self.ghg_type).strip().lower()),
            )
        if self.measurement_scope is not None:
            object.__setattr__(
                self,
                "measurement_scope",
                self.measurement_scope
                if isinstance(self.measurement_scope, EmissionsScope)
                else EmissionsScope(str(self.measurement_scope).strip().lower()),
            )
        if self.measurement_period is not None and not isinstance(self.measurement_period, ObservationWindow):
            raise TypeError("measurement_period must be an ObservationWindow or None")
        object.__setattr__(self, "measurement_methodology", _opt_text(self.measurement_methodology, "measurement_methodology"))
        object.__setattr__(self, "emissions_factor_source", _opt_text(self.emissions_factor_source, "emissions_factor_source"))
        if self.gwp_basis is not None:
            object.__setattr__(
                self,
                "gwp_basis",
                self.gwp_basis if isinstance(self.gwp_basis, GwpBasis) else GwpBasis(str(self.gwp_basis).strip().lower()),
            )
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(self, "physical_activity_basis", _opt_text(self.physical_activity_basis, "physical_activity_basis"))


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalObservation:
    """Common immutable base record for externally supplied environmental observations."""

    observation_id: str
    category: EnvironmentalCategory | str
    value: Decimal
    unit: str
    entity_or_facility_id: str | None = None
    commodity: str | None = None
    context: EnvironmentalMeasurementContext = field(default_factory=EnvironmentalMeasurementContext)
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(
            self,
            "category",
            self.category if isinstance(self.category, EnvironmentalCategory) else EnvironmentalCategory(str(self.category)),
        )
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "entity_or_facility_id", _opt_text(self.entity_or_facility_id, "entity_or_facility_id"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        if not isinstance(self.context, EnvironmentalMeasurementContext):
            raise TypeError("context must be an EnvironmentalMeasurementContext")
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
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
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

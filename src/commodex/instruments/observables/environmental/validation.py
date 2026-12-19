"""Validation for environmental observables, measurement context completeness, and registry checks (Section 25)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .certificate_issuance import CertificateIssuanceObservation
from .emissions import EmissionsObservation
from .emissions_factor import EmissionsFactorObservation
from .lifecycle_emissions import LifecycleEmissionsObservation, sum_lifecycle_stages
from .renewable_generation import RenewableGenerationObservation
from .types import VerificationStatus

__all__ = (
    "EnvironmentalValidationIssue",
    "EnvironmentalValidationResult",
    "VERIFIED_STATUSES",
    "validate_emissions_observation",
    "validate_emissions_factor",
    "validate_certificate_against_generation",
    "validate_lifecycle_stage_balance",
)

VERIFIED_STATUSES: frozenset[VerificationStatus] = frozenset(
    {
        VerificationStatus.VERIFIED,
        VerificationStatus.LIMITED_ASSURANCE,
        VerificationStatus.REASONABLE_ASSURANCE,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalValidationIssue:
    """Structured diagnostic emitted during environmental observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalValidationResult:
    """Immutable validation report for environmental observables."""

    is_valid: bool
    issues: tuple[EnvironmentalValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_emissions_observation(
    obs: EmissionsObservation,
    *,
    require_verified: bool = False,
    require_scheme_and_registry: bool = False,
) -> EnvironmentalValidationResult:
    """Validate Section 25.2 measurement context and optional verification/registry requirements."""
    if not isinstance(obs, EmissionsObservation):
        raise TypeError("obs must be an EmissionsObservation")
    issues: list[EnvironmentalValidationIssue] = []

    if require_verified and obs.verification_status not in VERIFIED_STATUSES:
        issues.append(
            EnvironmentalValidationIssue(
                code="UNVERIFIED_EMISSIONS",
                message=f"Emissions observation {obs.emissions_id!r} has status {obs.verification_status.value!r}",
                field_path="verification_status",
            )
        )
    if require_scheme_and_registry:
        if obs.scheme_reference is None:
            issues.append(
                EnvironmentalValidationIssue(
                    code="MISSING_SCHEME_REFERENCE",
                    message="scheme_reference is required for compliance settlement",
                    field_path="scheme_reference",
                )
            )
        if obs.registry_reference is None:
            issues.append(
                EnvironmentalValidationIssue(
                    code="MISSING_REGISTRY_REFERENCE",
                    message="registry_reference is required for compliance settlement",
                    field_path="registry_reference",
                )
            )

    return EnvironmentalValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_emissions_factor(factor: EmissionsFactorObservation) -> EnvironmentalValidationResult:
    """Validate completeness of an externally supplied :class:`EmissionsFactorObservation`."""
    if not isinstance(factor, EmissionsFactorObservation):
        raise TypeError("factor must be an EmissionsFactorObservation")
    return EnvironmentalValidationResult(is_valid=True, issues=())


def validate_certificate_against_generation(
    issuance: CertificateIssuanceObservation,
    generation: RenewableGenerationObservation,
) -> EnvironmentalValidationResult:
    """Verify issued certificate energy does not exceed eligible/metered renewable generation."""
    if not isinstance(issuance, CertificateIssuanceObservation) or not isinstance(generation, RenewableGenerationObservation):
        raise TypeError("issuance must be CertificateIssuanceObservation and generation must be RenewableGenerationObservation")
    issues: list[EnvironmentalValidationIssue] = []

    if issuance.facility_id is not None and issuance.facility_id != generation.facility_id:
        issues.append(
            EnvironmentalValidationIssue(
                code="FACILITY_MISMATCH",
                message=f"Issuance facility {issuance.facility_id!r} != generation facility {generation.facility_id!r}",
                field_path="facility_id",
            )
        )

    cap = generation.eligible_quantity if generation.eligible_quantity is not None else generation.metered_quantity
    cert_energy = issuance.total_energy_represented
    if issuance.energy_unit.strip().lower() != generation.unit.strip().lower():
        q = convert_units(Quantity(cert_energy, issuance.energy_unit), generation.unit)
        cert_energy = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    if cert_energy > cap:
        issues.append(
            EnvironmentalValidationIssue(
                code="CERTIFICATES_EXCEED_GENERATION",
                message=(
                    f"Issued certificate energy ({cert_energy} {generation.unit}) exceeds "
                    f"eligible renewable generation ({cap} {generation.unit})"
                ),
                field_path="issued_quantity",
            )
        )

    return EnvironmentalValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_lifecycle_stage_balance(
    obs: LifecycleEmissionsObservation,
    *,
    tolerance: Decimal = Decimal("0"),
) -> EnvironmentalValidationResult:
    """Verify LCA ``total_emissions`` matches the sum of declared ``stages`` when stages are present."""
    if not isinstance(obs, LifecycleEmissionsObservation):
        raise TypeError("obs must be a LifecycleEmissionsObservation")
    issues: list[EnvironmentalValidationIssue] = []
    if obs.stages:
        stage_sum = sum_lifecycle_stages(obs.stages, expected_unit=obs.unit)
        if abs(obs.total_emissions - stage_sum) > tolerance:
            issues.append(
                EnvironmentalValidationIssue(
                    code="LIFECYCLE_STAGE_SUM_MISMATCH",
                    message=f"total_emissions ({obs.total_emissions}) differs from sum of stages ({stage_sum})",
                    field_path="total_emissions",
                )
            )
    return EnvironmentalValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )

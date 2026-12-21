"""Independent outstanding prerequisites with a deterministic summary status."""

from dataclasses import dataclass
from enum import StrEnum


class SpotResolutionStatus(StrEnum):
    FULLY_RESOLVED = "fully_resolved"
    PARTIALLY_RESOLVED = "partially_resolved"
    AWAITING_CONTRACTUAL_INPUT = "awaiting_contractual_input"
    AWAITING_BENCHMARK_FIXING = "awaiting_benchmark_fixing"
    AWAITING_DELIVERY = "awaiting_delivery"
    AWAITING_MEASUREMENT = "awaiting_measurement"
    AWAITING_INSPECTION = "awaiting_inspection"
    AWAITING_ACCEPTANCE = "awaiting_acceptance"
    AWAITING_REGISTRY_TRANSFER = "awaiting_registry_transfer"
    INVALID = "invalid"
    DISPUTED = "disputed"


@dataclass(frozen=True, slots=True)
class SpotRequirement:
    stage: str
    name: str
    status: SpotResolutionStatus
    diagnostic_code: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotDiagnostic:
    code: str
    stage: str
    message: str
    severity: str
    reference: str | None = None


_CODES = {
    "payment_due_date": "unresolved_payment_date",
    "delivery_dates": "unresolved_delivery_dates",
    "measurement_conflict": "disputed_delivery_quantity",
    "delivery_conflict": "conflicting_delivery_records",
    "supply a contractual delivery point": "unresolved_delivery_location",
    "density": "missing_density",
    "calorific_value": "missing_calorific_value",
    "assay": "missing_quality_measurement",
    "quality_measurement": "missing_quality_measurement",
    "quantity_tolerance": "quantity_outside_tolerance",
    "certificate_vintage": "ineligible_certificate_vintage",
    "delivery_sequence": "invalid_delivery_sequence",
    "quotation_unit": "incompatible_quotation_units",
}


def _code(item):
    if item.diagnostic_code:
        return item.diagnostic_code
    name = item.name.lower()
    if name in _CODES:
        return _CODES[name]
    if name.startswith("fx:"):
        return "missing_fx_fixing"
    if name.startswith(("assay:", "quality:")):
        return "missing_quality_measurement"
    if "spot convention" in name or "excludes spot" in name:
        return "unsupported_market_convention"
    if item.status == SpotResolutionStatus.INVALID:
        if "vintage" in name:
            return "ineligible_certificate_vintage"
        if "tolerance" in name:
            return "quantity_outside_tolerance"
        if "conflicting delivery" in name or "duplicate delivery" in name:
            return "conflicting_delivery_records"
        if "delivery sequence" in name or "delivery completion precedes" in name:
            return "invalid_delivery_sequence"
        return "invalid_definition"
    if item.status == SpotResolutionStatus.DISPUTED:
        return "disputed_input"
    if item.status == SpotResolutionStatus.AWAITING_BENCHMARK_FIXING:
        return "missing_benchmark_fixing"
    return item.status.value


def diagnostics_for(requirements, pricing):
    for item in requirements:
        code = _code(item)
        error = item.status in (SpotResolutionStatus.INVALID, SpotResolutionStatus.DISPUTED)
        yield SpotDiagnostic(code=code, stage=item.stage, reference=item.name,
                             severity="error" if error else "warning",
                             message=f"{code.replace('_', ' ').capitalize()} ({item.name})")
    for resolution in pricing.resolutions if pricing else ():
        record = resolution.observation
        if record and record.supersedes_id:
            yield SpotDiagnostic(code="superseded_observation", stage="pricing", severity="info",
                                 reference=record.supersedes_id,
                                 message=f"Replaced by observation {record.observation_id}")
        for rejected in resolution.rejected_candidates:
            code = "superseded_observation" if rejected.reason.startswith("Superseded") else "rejected_observation"
            yield SpotDiagnostic(code=code, stage="pricing", severity="info",
                                 reference=rejected.observation_id, message=rejected.reason)

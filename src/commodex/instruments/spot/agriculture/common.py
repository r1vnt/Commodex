"""Shared agricultural purchase terms and checks against supplied lot evidence."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar

from ....core.units import Q_
from ....core.units.analytical_basis import AgriculturalQualityBase, QualityThreshold
from ....core.units.assays.base import scale_mass
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...specifications.quality.certification import check_certifications
from ...specifications.quality.enums import ComplianceStatus
from ...specifications.quality.inspection import QualityFinding, QualityValidationResult
from ...specifications.quality.origin import check_origin
from ...specifications.quality.substitution import QualitySubstitutionRule, validate_quality_substitution
from ...specifications.quantity.lot_size import LotSizeSpecification
from ..contracts import AuctionResult, TenderAward, WarehouseReceiptTransfer
from ..contracts.commodity import CommoditySpot, references
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import QuantityObservation


class PurchaseMethod(StrEnum):
    FARM_GATE = "farm_gate"
    GRAIN_ELEVATOR = "grain_elevator"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    MERCHANT = "merchant"
    PROCESSOR = "processor"
    AUCTION = "auction"
    IMPORT_TENDER = "import_tender"
    EXPORT_TENDER = "export_tender"
    DIRECT_PRODUCER = "direct_producer"
    DELIVERED_TO_MILL = "delivered_to_mill"
    PORT = "port"
    VESSEL = "vessel"


def percentage(value, name):
    value = _exact_decimal(value, name)
    if not 0 <= value <= 100:
        raise SpotValidationError(f"{name} must be in percentage points from 0 to 100")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class CropQuality(AgriculturalQualityBase):
    """As-received crop measurements for lots without a more specialised Core model."""

    moisture_pct: Decimal | None = None
    protein_pct: Decimal | None = None
    oil_content_pct: Decimal | None = None
    foreign_material_pct: Decimal | None = None
    damage_pct: Decimal | None = None
    test_weight_kg_per_hl: Decimal | None = None

    def __post_init__(self):
        for name in ("moisture_pct", "protein_pct", "oil_content_pct", "foreign_material_pct", "damage_pct"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, percentage(getattr(self, name), name))
        if self.test_weight_kg_per_hl is not None:
            weight = _exact_decimal(self.test_weight_kg_per_hl, "test weight")
            if weight <= 0:
                raise SpotValidationError("Expected positive test weight")
            object.__setattr__(self, "test_weight_kg_per_hl", weight)


@dataclass(frozen=True, slots=True, kw_only=True)
class AgriculturalTerms:
    """Threshold keys use Core quality attribute names and their declared measurement bases."""

    crop_year: int | str | None = None
    harvest_year: int | None = None
    origins: tuple[str, ...] = ()
    variety: str | None = None
    limits: Mapping[str, QualityThreshold] = field(default_factory=dict)
    cleaning_deduction_pct: Decimal | None = None
    organic_certificates: tuple[str, ...] = ()
    sustainability_certificates: tuple[str, ...] = ()
    identity_preservation_reference: str | None = None
    packaging: str | None = None
    lot_id: str | None = None
    lot_size: LotSizeSpecification | None = None
    sampling_reference: str | None = None
    inspection_reference: str | None = None
    substitution: QualitySubstitutionRule | None = None

    def __post_init__(self):
        for name in ("crop_year", "harvest_year"):
            year = getattr(self, name)
            if name == "crop_year" and isinstance(year, str):
                object.__setattr__(self, name, _text(year, name))
            elif year is not None and (type(year) is not int or not 1 <= year <= 9999):
                raise SpotValidationError(f"Invalid {name}")
        for name in ("variety", "packaging", "lot_id", "identity_preservation_reference",
                     "sampling_reference", "inspection_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        for name in ("origins", "organic_certificates", "sustainability_certificates"):
            object.__setattr__(self, name, references(getattr(self, name), name))
        limits = {}
        for key, bound in self.limits.items():
            key = _text(key, "quality attribute")
            if key.startswith("_") or key in limits or not isinstance(bound, QualityThreshold):
                raise SpotValidationError("Expected distinct named Core quality thresholds")
            limits[key] = bound
        object.__setattr__(self, "limits", MappingProxyType(limits))
        if self.cleaning_deduction_pct is not None:
            object.__setattr__(self, "cleaning_deduction_pct", percentage(self.cleaning_deduction_pct, "cleaning"))
        if self.lot_size is not None and not isinstance(self.lot_size, LotSizeSpecification):
            raise TypeError("Expected a lot size specification")
        if self.substitution is not None and not isinstance(self.substitution, QualitySubstitutionRule):
            raise TypeError("Expected a grade substitution convention")

    def substitute(self, grade_id, *, buyer_consented=False):
        if self.substitution is None:
            raise MissingSpotInputError("No contractual substitution rule supplied")
        if type(buyer_consented) is not bool:
            raise TypeError("Expected explicit consent status")
        return validate_quality_substitution(self.substitution, grade_id, buyer_consented=buyer_consented)

    def clean_mass(self, gross):
        """Apply only the specified proportional dockage, independently of moisture."""
        if self.cleaning_deduction_pct is None:
            raise MissingSpotInputError("Missing cleaning deduction")
        return scale_mass(gross, 1 - self.cleaning_deduction_pct / 100)


@dataclass(frozen=True, slots=True, kw_only=True)
class AgriculturalSpot(CommoditySpot):
    terms: AgriculturalTerms = field(default_factory=AgriculturalTerms)
    purchase_methods: tuple[PurchaseMethod, ...] = ()
    origin: str | None = None
    quality: AgriculturalQualityBase | None = None
    quality_types: ClassVar[tuple[type, ...]] = (CropQuality,)

    def __post_init__(self):
        CommoditySpot.__post_init__(self)
        if not isinstance(self.terms, AgriculturalTerms):
            raise TypeError("Expected agricultural purchase terms")
        if self.origin is not None:
            object.__setattr__(self, "origin", _text(self.origin, "origin"))
        if self.quality is not None and not isinstance(self.quality, self.quality_types):
            raise SpotValidationError("Incompatible quality model for this commodity")
        methods = tuple(PurchaseMethod(m) for m in self.purchase_methods)
        if len(set(methods)) != len(methods):
            raise SpotValidationError("Duplicate purchase method")
        for method, evidence, expected in (
            (PurchaseMethod.AUCTION, self.contract.award, AuctionResult),
            (PurchaseMethod.IMPORT_TENDER, self.contract.award, TenderAward),
            (PurchaseMethod.EXPORT_TENDER, self.contract.award, TenderAward),
            (PurchaseMethod.WAREHOUSE_RECEIPT, self.contract.transfer, WarehouseReceiptTransfer),
        ):
            if method in methods and not isinstance(evidence, expected):
                raise MissingSpotInputError(f"Missing {method} evidence")
        object.__setattr__(self, "purchase_methods", methods)

    def inspect_lot(self, *, certificates=None, evidence=None):
        """Screen numeric attributes, provenance and document references without inferring acceptance."""
        findings = []
        terms = self.terms
        if terms.origins:
            findings.append(QualityFinding("origin", check_origin(terms.origins, self.origin)))
        required = terms.organic_certificates + terms.sustainability_certificates
        if required:
            findings.append(QualityFinding("certification", check_certifications(required, certificates)))
        documents = (terms.sampling_reference, terms.inspection_reference, terms.identity_preservation_reference)
        supplied = None if evidence is None else references(evidence, "evidence")
        for ref in documents:
            if ref:
                findings.append(QualityFinding(ref, check_certifications((ref,), supplied)))
        for name, threshold in terms.limits.items():
            value = getattr(self.quality, name, None)
            if value is None:
                findings.append(QualityFinding(name, ComplianceStatus.INSUFFICIENT_INFORMATION))
                continue
            if hasattr(value, "units"):
                raise SpotValidationError("Select a unit-specific quality field for test weight")
            audit = self.quality.evaluate_thresholds({name: threshold})
            status = ComplianceStatus.COMPLIANT if audit.passed else ComplianceStatus.NON_COMPLIANT
            findings.append(QualityFinding(name, status, f"Deviation {audit.deviations[name]}"))
        return QualityValidationResult(tuple(findings))


def reference_volume(quantity):
    """Keep the exact SI litre factor when passing Decimal quantities to Core density assays."""
    if quantity.units == Q_(1, "liter").units:
        return Q_(_exact_decimal(quantity.magnitude, "litres") / 1000, "m^3")
    return quantity


def check_weight(record):
    if record is not None and (
        not isinstance(record, QuantityObservation) or not record.quantity.is_compatible_with("kg")
    ):
        raise SpotValidationError("Expected a measured mass observation")

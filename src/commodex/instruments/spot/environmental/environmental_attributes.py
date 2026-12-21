"""Contractual environmental attributes and evidence supplied by registry users."""

from dataclasses import dataclass
from datetime import date
from typing import ClassVar
from zoneinfo import ZoneInfo

from ...lifecycle.enums import LifecycleEventType
from ...lifecycle.events.factory import create_observed_event
from ...lifecycle.events.identifiers import make_event_id
from ...observables.entitlements import (
    EligibilityOutcome, EntitlementCancellationObservation, EntitlementKind,
    EntitlementRetirementObservation, EntitlementSurrenderObservation,
    EntitlementTransferObservation, RegistryEntitlementStatus, is_transferable_status,
)
from ...observables.entitlements.types import _opt_date, _opt_text
from ...observables.enums import ObservationOrigin, ObservationStatus
from ...observables.environmental.types import VerificationStatus
from ...specifications.identifiers import _text
from ..contracts import CertificateTransfer
from ..contracts.commodity import CommoditySpot, references
from ..delivery import DeliveryLocations
from ..delivery.methods import resolve_delivery_method
from ..enums import DeliveryMechanism, SettlementMethod
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..references import LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalTerms:
    """Registry-specific serial expressions and rule references are opaque identifiers."""

    programme_id: str
    registry_id: str
    registry_timezone: str | None = None
    compliance_scheme: str | None = None
    jurisdiction: str | None = None
    vintage: int | str | None = None
    project_id: str | None = None
    methodology_reference: str | None = None
    eligible_activity: str | None = None
    technology: str | None = None
    verification_status: VerificationStatus | None = None
    issuance_status: RegistryEntitlementStatus | None = None
    transfer_eligibility: EligibilityOutcome = EligibilityOutcome.UNKNOWN
    expiry_date: date | None = None
    serial_numbers: tuple[str, ...] = ()
    serial_ranges: tuple[str, ...] = ()
    ownership_references: tuple[str, ...] = ()
    banking_restrictions: tuple[str, ...] = ()
    replacement_obligations: tuple[str, ...] = ()
    invalidation_conditions: tuple[str, ...] = ()
    retirement_restrictions: tuple[str, ...] = ()

    def __post_init__(self):
        for key in ("programme_id", "registry_id"):
            object.__setattr__(self, key, _text(getattr(self, key), key))
        for key in ("registry_timezone", "compliance_scheme", "jurisdiction", "project_id", "methodology_reference",
                    "eligible_activity", "technology"):
            object.__setattr__(self, key, _opt_text(getattr(self, key), key))
        if self.registry_timezone:
            ZoneInfo(self.registry_timezone)
        if type(self.vintage) is int:
            if not 1 <= self.vintage <= 9999:
                raise SpotValidationError("Invalid vintage year")
        else:
            object.__setattr__(self, "vintage", _opt_text(self.vintage, "vintage"))
        _opt_date(self.expiry_date, "expiry_date")
        for key, enum in (("verification_status", VerificationStatus), ("issuance_status", RegistryEntitlementStatus)):
            if getattr(self, key) is not None:
                object.__setattr__(self, key, enum(getattr(self, key)))
        object.__setattr__(self, "transfer_eligibility", EligibilityOutcome(self.transfer_eligibility))
        for key in ("serial_numbers", "serial_ranges", "ownership_references", "banking_restrictions",
                    "replacement_obligations", "invalidation_conditions", "retirement_restrictions"):
            object.__setattr__(self, key, references(getattr(self, key), key))
        serials = self.serial_numbers + self.serial_ranges
        if len(set(serials)) != len(serials):
            raise SpotValidationError("Duplicate certificate serial reference")

    def eligibility_on(self, day: date) -> EligibilityOutcome:
        """The contractual expiry date is inclusive. No scheme rules are inferred."""
        if type(day) is not date:
            raise TypeError("Supply the registry business date")
        if self.expiry_date and day > self.expiry_date:
            return EligibilityOutcome.EXPIRED
        if self.issuance_status and not is_transferable_status(self.issuance_status):
            return EligibilityOutcome.INELIGIBLE
        return self.transfer_eligibility

    def require_eligible(self, at, *, registry_date=None):
        if self.registry_timezone:
            day = at.astimezone(ZoneInfo(self.registry_timezone)).date()
            if registry_date is not None and day != registry_date:
                raise SpotValidationError("Inconsistent registry date")
        elif registry_date is not None:
            day = registry_date
        elif self.expiry_date:
            raise MissingSpotInputError("Supply the registry timezone for expiry checks")
        else:
            day = at.date()
        if self.eligibility_on(day) != EligibilityOutcome.ELIGIBLE:
            raise MissingSpotInputError("Transfer requires explicit eligibility on the registry date")


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalAttributeSpot(CommoditySpot):
    terms: EnvironmentalTerms
    attribute_type: ClassVar[str] = "custom"
    entitlement_kind: ClassVar[EntitlementKind] = EntitlementKind.CUSTOM

    def __post_init__(self):
        CommoditySpot.__post_init__(self)
        if not isinstance(self.terms, EnvironmentalTerms):
            raise TypeError("Supply environmental terms")
        transfer = self.contract.transfer
        if not isinstance(transfer, CertificateTransfer) or transfer.registry_id != self.terms.registry_id:
            raise SpotValidationError("Expected a certificate contract with the agreed registry")
        delivery = self.instrument.delivery_terms
        if delivery.location_reference and delivery.location_reference.location_id != transfer.registry_id:
            raise SpotValidationError("Registry differs from delivery point")
        resolve_delivery_method(delivery.delivery_mechanism, DeliveryMechanism.REGISTRY)
        settlement = self.instrument.settlement_terms
        for item in (settlement, settlement.settlement_definition):
            if item is not None:
                if item.settlement_method != SettlementMethod.REGISTRY_TRANSFER:
                    raise SpotValidationError("Expected registry settlement")
                resolve_delivery_method(item.delivery_mechanism, DeliveryMechanism.REGISTRY)

    def delivery_obligation(self, *, obligation_id, locations=None, mechanism=DeliveryMechanism.REGISTRY, **terms):
        locations = locations or DeliveryLocations(commercial=LocationReference(location_id=self.terms.registry_id))
        return CommoditySpot.delivery_obligation(self, locations=locations, mechanism=mechanism,
                                                 obligation_id=obligation_id, **terms)

    def settlement(self, *, trade, payment, obligation_id):
        from .settlement import RegistrySettlement
        return RegistrySettlement(spot=self, trade=trade, payment=payment, obligation_id=obligation_id)

    def validate_evidence(self, record):
        if record.origin != ObservationOrigin.OBSERVED or record.status not in (
            ObservationStatus.FINAL, ObservationStatus.CORRECTED
        ) or not record.source_reference:
            raise MissingSpotInputError("Supply a sourced, confirmed registry record")
        if (record.registry_reference != self.terms.registry_id or record.entitlement_kind != self.entitlement_kind
                or record.entitlement_reference != self.contract.transfer.entitlement_reference
                or record.unit != self.instrument.get_quantity_definition().unit):
            raise SpotValidationError("Registry record does not match the contracted entitlement")
        scheme = getattr(record, "scheme_reference", None)
        if scheme and self.terms.compliance_scheme and scheme != self.terms.compliance_scheme:
            raise SpotValidationError("Conflicting scheme")
        serial = getattr(record, "serial_number_range", None)
        serials = self.terms.serial_numbers + self.terms.serial_ranges
        if serials and serial and serial not in serials:
            raise SpotValidationError("Serial reference outside the agreed lot")
        if serials and isinstance(record, EntitlementTransferObservation) and not serial:
            raise MissingSpotInputError("Supply the transferred serial reference")

    def disposition_event(self, record):
        """Record a separate registry fact without changing payment or purchase performance."""
        if isinstance(record, EntitlementRetirementObservation):
            kind = LifecycleEventType.CERTIFICATE_RETIREMENT
            ref, at, quantity = record.retirement_id, record.retired_at, record.retired_quantity
        elif isinstance(record, EntitlementCancellationObservation):
            kind = LifecycleEventType.CERTIFICATE_CANCELLATION
            ref, at, quantity = record.cancellation_id, record.cancelled_at, record.cancelled_quantity
        elif isinstance(record, EntitlementSurrenderObservation):
            kind = LifecycleEventType.CERTIFICATE_SURRENDER
            ref, at, quantity = record.surrender_id, record.surrendered_at, record.surrendered_quantity
        else:
            raise TypeError("Expected retirement, cancellation or surrender evidence")
        self.validate_evidence(record)
        return create_observed_event(
            instrument_id=self.instrument.instrument_id, event_type=kind, occurred_at=at,
            event_id=make_event_id(self.instrument.instrument_id, kind, discriminator=f"{self.terms.registry_id}:{ref}"),
            source_id=record.source_reference, published_at=record.published_at, evidence_reference=ref,
            payload={"registry_id": self.terms.registry_id, "entitlement_reference": record.entitlement_reference,
                     "quantity": quantity, "unit": record.unit, "account_reference": record.account_reference},
        ).to_lifecycle_event()

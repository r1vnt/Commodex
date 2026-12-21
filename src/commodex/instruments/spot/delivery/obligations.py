"""Bind a Spot contract or one allocated instalment to Lifecycle."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from ...cashflows.money import _exact_decimal
from ...lifecycle.types import LifecycleMetadata
from ...lifecycle.delivery import (
    DeliveryMode, DeliveryObligationState, record_continuous_flow, record_discrete_delivery,
    record_entitlement_transfer, record_risk_transfer, record_title_transfer,
)
from ..enums import DeliveryMechanism
from ..exceptions import (
    ConflictingDeliveryRecordError, InvalidTransferReferenceError,
    MissingSpotInputError, SpotValidationError,
)
from .delivery_terms import CommercialDeliveryTerms
from .locations import DeliveryLocations
from .methods import TRANSFER_KINDS, resolve_delivery_method

if TYPE_CHECKING:
    from ..contracts import SpotContract


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotDeliveryObligation:
    state: DeliveryObligationState
    locations: DeliveryLocations
    terms: CommercialDeliveryTerms
    mechanism: DeliveryMechanism
    contract_id: str | None
    contract_version: str
    instalment_id: str | None
    grade_id: str | None
    partial_permitted: bool | None
    entitlement_reference: str | None
    receiving_account: str | None
    title_reference: str | None = None

    def record_title(self, *, trigger, payment_reference=None, document_references=(), **evidence):
        rule = self.terms.title
        if rule is None or rule.trigger != trigger:
            raise SpotValidationError("Expected the agreed title transfer trigger")
        if rule.requires_payment and not payment_reference:
            raise MissingSpotInputError("Missing payment evidence for title transfer")
        if rule.document_trigger and rule.document_trigger not in document_references:
            raise MissingSpotInputError("Missing title transfer document")
        docs = tuple(document_references) + ((payment_reference,) if payment_reference else ())
        return record_title_transfer(self.state, trigger=trigger, document_references=docs, **evidence)

    def record_risk(self, *, trigger, **evidence):
        if self.terms.risk is None or self.terms.risk.trigger != trigger:
            raise SpotValidationError("Expected the agreed risk transfer trigger")
        return record_risk_transfer(self.state, trigger=trigger, **evidence)

    def record(self, *, delivery_id, quantity, delivered_at, source_id, period=None,
               entitlement_reference=None, document_references=()):
        """Record supplied performance in contract units. Continue with replace(plan, state=result.state)."""
        state = self.state
        quantity = _exact_decimal(quantity, "delivered quantity")
        point = self.locations.commercial.location_id
        if any(r.delivery_id == delivery_id for r in state.records):
            raise ConflictingDeliveryRecordError("Duplicate delivery identifier")
        if period is not None and state.mode != DeliveryMode.CONTINUOUS:
            raise SpotValidationError("Only metered flows take a delivery interval")
        if entitlement_reference is not None and state.mode != DeliveryMode.ENTITLEMENT:
            raise InvalidTransferReferenceError("Unexpected transfer reference")
        if document_references and state.mode != DeliveryMode.DISCRETE:
            raise SpotValidationError("Record supporting documents separately for flows and transfers")
        if self.partial_permitted is False and quantity < state.contracted_quantity:
            raise SpotValidationError("Partial performance is not permitted")
        if state.mode == DeliveryMode.ENTITLEMENT:
            if self.entitlement_reference and entitlement_reference not in (None, self.entitlement_reference):
                raise InvalidTransferReferenceError("Conflicting entitlement reference")
            reference = self.entitlement_reference or entitlement_reference
            if not reference:
                raise MissingSpotInputError("A transfer reference is required")
            result = record_entitlement_transfer(
                state, delivery_id=delivery_id, quantity=quantity, quantity_unit=state.quantity_unit,
                transferred_at=delivered_at, transfer_kind=TRANSFER_KINDS[self.mechanism],
                entitlement_reference=reference, registry_or_custodian=point, source_id=source_id,
            )
            payload = {**result.event.payload, "receiving_account": self.receiving_account}
            return replace(result, event=replace(result.event, payload=payload))
        if state.mode == DeliveryMode.CONTINUOUS:
            if period is None or (state.delivery_periods and period not in state.delivery_periods):
                raise SpotValidationError("Supply an eligible metering interval")
            return record_continuous_flow(
                state, delivery_id=delivery_id, period=period, metered_quantity=quantity,
                quantity_unit=state.quantity_unit, delivery_location=point, recorded_at=delivered_at,
                source_id=source_id, mechanism=state.mechanism, accepted=False,
            )
        return record_discrete_delivery(
            state, delivery_id=delivery_id, quantity=quantity, quantity_unit=state.quantity_unit,
            delivered_at=delivered_at, delivery_location=point, source_id=source_id,
            mechanism=state.mechanism, grade_id=self.grade_id, document_references=document_references,
            allow_partial=self.partial_permitted is not False,
        )


def create_delivery_obligation(contract: SpotContract, *, obligation_id: str,
                               locations: DeliveryLocations, mechanism: DeliveryMechanism,
                               terms: CommercialDeliveryTerms | None = None, instalment_id=None,
                               mode=None, periods=(), tolerance=None) -> SpotDeliveryObligation:
    from ..contracts import CertificateTransfer, WarehouseReceiptTransfer

    instrument = contract.instrument
    base = instrument.delivery_terms
    method = DeliveryMechanism(mechanism)
    core_method = resolve_delivery_method(base.delivery_mechanism, method)
    resolve_delivery_method(instrument.settlement_terms.delivery_mechanism, method)
    if terms is None:
        terms = CommercialDeliveryTerms(deliverer=contract.parties.seller, recipient=contract.parties.buyer)
    if not isinstance(terms, CommercialDeliveryTerms) or not isinstance(locations, DeliveryLocations):
        raise SpotValidationError("Expected commercial terms and delivery locations")
    if terms.recipient not in (contract.parties.buyer, contract.parties.seller) and not terms.nomination_reference:
        raise MissingSpotInputError("Third-party receipt requires a nomination reference")
    if base.incoterm and (not terms.incoterm or terms.incoterm.code != base.incoterm):
        raise SpotValidationError("Supply matching Incoterm particulars")
    quantity = contract.quantity
    if quantity is None:
        raise MissingSpotInputError("Resolve the contractual delivery quantity first")
    start = base.delivery_start or instrument.dates.delivery_commencement
    end = base.delivery_end or instrument.dates.delivery_completion
    location, grade = base.location_reference, base.grade_reference
    items = contract.physical.instalments if contract.physical else ()
    acceptance_condition = None
    if items or instalment_id is not None:
        item = next((i for i in items if i.instalment_id == instalment_id), None)
        if item is None:
            raise SpotValidationError("Select a contractual instalment")
        start = end = item.delivery_date
        acceptance_condition = item.acceptance_condition
        quantity, location, grade = item.quantity, item.location, item.grade
    point = locations.commercial.location_id
    if location and location.location_id != point:
        raise SpotValidationError("Delivery point differs from agreed location")
    transfer = contract.transfer
    reference = account = None
    if isinstance(transfer, CertificateTransfer):
        if method != DeliveryMechanism.REGISTRY or point != transfer.registry_id:
            raise InvalidTransferReferenceError("Incorrect registry transfer")
        reference, account = transfer.entitlement_reference, transfer.receiving_account
    elif isinstance(transfer, WarehouseReceiptTransfer):
        if method != DeliveryMechanism.WAREHOUSE_TITLE_TRANSFER or point != transfer.warehouse.location_id:
            raise InvalidTransferReferenceError("Incorrect warehouse transfer")
        reference = transfer.receipt_id
    entitlement = method in TRANSFER_KINDS
    if mode is None:
        mode = DeliveryMode.ENTITLEMENT if entitlement else DeliveryMode.DISCRETE
    if (DeliveryMode(mode) == DeliveryMode.ENTITLEMENT) != entitlement:
        raise SpotValidationError("Delivery mode conflicts with transfer mechanism")
    state = DeliveryObligationState(
        obligation_id=obligation_id, instrument_id=instrument.instrument_id, contracted_quantity=quantity,
        quantity_unit=instrument.get_quantity_definition().unit, mode=mode, mechanism=core_method,
        delivery_locations=(point,), delivery_periods=tuple(periods), tolerance=tolerance,
        first_delivery_date=start.date() if isinstance(start, datetime) else start,
        last_delivery_date=end.date() if isinstance(end, datetime) else end,
        specification_version=instrument.specification.version,
        metadata=LifecycleMetadata(attributes={
            "contract_id": instrument.contract_id, "contract_version": contract.version,
            "instalment_id": instalment_id, "deliverer": terms.deliverer.party_id,
            "recipient": terms.recipient.party_id, "nomination_reference": terms.nomination_reference,
            "receiving_account": account, "entitlement_reference": reference,
            "acceptance_condition": acceptance_condition,
        }),
    )
    return SpotDeliveryObligation(
        state=state, locations=locations, terms=terms, mechanism=method,
        contract_id=instrument.contract_id, contract_version=contract.version, instalment_id=instalment_id,
        grade_id=grade.grade_id if grade else None, partial_permitted=base.partial_delivery_permitted,
        entitlement_reference=reference, receiving_account=account,
        title_reference=transfer.title_reference if isinstance(transfer, WarehouseReceiptTransfer) else None,
    )

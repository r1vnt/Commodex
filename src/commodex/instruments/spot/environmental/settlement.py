"""Immutable settlement history for an executed certificate trade."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime

from ....core.conventions.settlement.types import CashObligation
from ...lifecycle.enums import LifecycleEventStatus, LifecycleEventType as Event
from ...lifecycle.events.factory import create_observed_event
from ...lifecycle.events.identifiers import make_event_id
from ...lifecycle.types import LifecycleEvent
from ...observables.entitlements import EntitlementTransferObservation
from ...observables.entitlements.types import _req_utc
from ...specifications.identifiers import _text
from ..base import SpotTrade
from ..delivery import SpotDeliveryObligation
from ..exceptions import SpotValidationError
from .environmental_attributes import EnvironmentalAttributeSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class TransferInstruction:
    instruction_id: str
    occurred_at: datetime
    source_id: str
    registry_date: date

    def __post_init__(self):
        for name in ("instruction_id", "source_id"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "occurred_at", _req_utc(self.occurred_at, "occurred_at"))
        if type(self.registry_date) is not date:
            raise TypeError("Supply a registry business date")


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistrySettlement:
    """A supplied payment remains independent of any certificate events.

    Instruction and pending evidence are optional for historical imports. Only
    observed confirmation records contribute to delivered quantity.
    """

    spot: EnvironmentalAttributeSpot
    trade: SpotTrade
    payment: CashObligation
    obligation_id: str
    instruction: TransferInstruction | None = None
    pending: TransferInstruction | None = None
    confirmations: tuple[EntitlementTransferObservation, ...] = ()
    delivery: SpotDeliveryObligation = field(init=False)
    events: tuple[LifecycleEvent, ...] = field(init=False)

    def __post_init__(self):
        contract = self.spot.contract
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        instrument = contract.instrument
        if not isinstance(self.trade, SpotTrade) or self.trade.instrument != instrument or self.trade.quantity != contract.quantity:
            raise SpotValidationError("Execution differs from contract")
        parties = {contract.parties.buyer.party_id, contract.parties.seller.party_id}
        buyer_side, other_side = contract.parties.parties(self.trade.direction)
        if (self.trade.party.party_id, self.trade.counterparty.party_id) != (buyer_side.party_id, other_side.party_id):
            raise SpotValidationError("Execution parties differ from contract")
        payment = self.payment
        if not isinstance(payment, CashObligation) or (
            payment.contract_id != instrument.contract_id or payment.obligation_id == self.obligation_id
            or {payment.payer_id, payment.receiver_id} != parties
            or instrument.settlement_terms.settlement_currency not in (None, payment.currency)
        ):
            raise SpotValidationError("Expected a separate matching cash obligation")
        plan = self.spot.delivery_obligation(obligation_id=self.obligation_id)
        events = []
        last = None
        transfer = contract.transfer

        def append(kind, ref, at, source, published_at=None, *, status=LifecycleEventStatus.OCCURRED, **payload):
            nonlocal last
            if last is not None and at < last:
                raise SpotValidationError("Out-of-order transfer evidence")
            last = at
            events.append(create_observed_event(
                instrument_id=instrument.instrument_id, event_type=kind,
                event_id=make_event_id(instrument.instrument_id, kind, discriminator=f"{self.obligation_id}:{ref}"),
                occurred_at=at, source_id=source, evidence_reference=ref, published_at=published_at, status=status,
                dependencies=(events[-1].event_id,) if events else (),
                specification_version=instrument.specification.version,
                payload={"trade_id": self.trade.trade_id, "obligation_id": self.obligation_id,
                         "registry_id": transfer.registry_id, "entitlement_reference": transfer.entitlement_reference,
                         "receiving_account": transfer.receiving_account, **payload},
            ).to_lifecycle_event())

        for kind, item in ((Event.REGISTRY_TRANSFER_INSTRUCTED, self.instruction),
                           (Event.REGISTRY_TRANSFER_PENDING, self.pending)):
            if item is None:
                continue
            if not isinstance(item, TransferInstruction):
                raise TypeError("Expected transfer instruction evidence")
            if self.instruction and item.instruction_id != self.instruction.instruction_id:
                raise SpotValidationError("Pending record concerns another instruction")
            self.spot.terms.require_eligible(item.occurred_at, registry_date=item.registry_date)
            append(kind, item.instruction_id, item.occurred_at, item.source_id, registry_date=item.registry_date,
                   status=LifecycleEventStatus.PENDING if kind == Event.REGISTRY_TRANSFER_PENDING
                   else LifecycleEventStatus.OCCURRED)

        object.__setattr__(self, "confirmations", tuple(self.confirmations))
        remaining = plan.state.contracted_quantity
        serials = set()
        for record in self.confirmations:
            if not isinstance(record, EntitlementTransferObservation):
                raise TypeError("Expected external entitlement transfer evidence")
            self.spot.validate_evidence(record)
            self.spot.terms.require_eligible(record.transferred_at)
            if record.to_account_reference != transfer.receiving_account or record.transferred_quantity > remaining:
                raise SpotValidationError("Incorrect receiving account or excess quantity")
            if record.serial_number_range:
                if record.serial_number_range in serials:
                    raise SpotValidationError("Duplicate certificate serial reference")
                serials.add(record.serial_number_range)
            result = plan.record(delivery_id=record.transfer_id, quantity=record.transferred_quantity,
                                 delivered_at=record.transferred_at, source_id=record.source_reference)
            plan = replace(plan, state=result.state)
            remaining -= record.transferred_quantity
            append(Event.REGISTRY_TRANSFER_CONFIRMED, record.transfer_id, record.transferred_at,
                   record.source_reference, record.published_at, quantity=record.transferred_quantity,
                   status=LifecycleEventStatus.PARTIALLY_COMPLETED if remaining else LifecycleEventStatus.COMPLETED,
                   unit=record.unit, outstanding_quantity=remaining, serial_number_range=record.serial_number_range)
        required_serials = self.spot.terms.serial_numbers + self.spot.terms.serial_ranges
        if not remaining and serials != set(required_serials) and required_serials:
            raise SpotValidationError("Confirmation omits agreed serial references")
        object.__setattr__(self, "delivery", plan)
        object.__setattr__(self, "events", tuple(events))

    def instruct(self, evidence: TransferInstruction):
        if self.events:
            raise SpotValidationError("Transfer has already started")
        return replace(self, instruction=evidence)

    def mark_pending(self, evidence: TransferInstruction):
        if self.pending or self.confirmations:
            raise SpotValidationError("Cannot repeat or reopen a pending transfer")
        return replace(self, pending=evidence)

    def confirm(self, record: EntitlementTransferObservation):
        return replace(self, confirmations=(*self.confirmations, record))

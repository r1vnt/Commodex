"""Evidence-based discharge of surviving obligations, without initiating transfers."""

from ...specifications.identifiers import ContractId
from ..delivery.types import DeliveryLifecycleStatus, DeliveryObligationState
from ..payments.types import PaymentState
from ..settlement.types import SettlementState
from ..types import _compare_same_precision, _temporal_point
from .types import (
    CashObligation, PhysicalObligation, TerminationEventKind as Kind, TerminationState, _apply,
)


def termination_from_settlement(settlement: SettlementState, *, contract_id,
                                contractual_end=None) -> TerminationState:
    """Capture outstanding Core obligations for one contract at the supplied snapshot."""
    if not isinstance(settlement, SettlementState):
        raise TypeError("Expected SettlementState")
    contract_id = ContractId(contract_id)
    if not any(o.contract_id == contract_id for record in settlement.active_records()
               for o in record.obligations):
        raise LookupError("No active settlement evidence for this contract")
    items = tuple(o for o in settlement.outstanding_obligations() if o.contract_id == contract_id)
    return TerminationState(instrument_id=settlement.instrument_id, contract_id=contract_id,
                            contractual_end=contractual_end, obligations=items)


def get_residual_obligations(state: TerminationState):
    return state.residual_obligations


def confirm_discharge(state, *, obligation_id, evidence_reference, record_id, occurred_at, source_id):
    """Record an explicit external confirmation of full discharge of one obligation."""
    return _apply(state, Kind.DISCHARGE, obligation_ids=(obligation_id,), record_id=record_id,
                  occurred_at=occurred_at, source_id=source_id, evidence_reference=evidence_reference)


def _outstanding(state, obligation_id, evidence):
    if evidence.instrument_id != state.instrument_id:
        raise ValueError("Discharge evidence belongs to another instrument")
    for item in state.residual_obligations:
        if item.obligation_id == obligation_id:
            return item
    raise KeyError(f"No outstanding obligation {obligation_id!r}")


def confirm_payment_discharge(state, payments: PaymentState, *, obligation_id, occurred_at,
                              record_id, source_id, evidence_reference):
    """Require reconciled payment, invoicing and true-up evidence at the cutoff."""
    if not isinstance(payments, PaymentState):
        raise TypeError("Expected PaymentState")
    item = _outstanding(state, obligation_id, payments)
    if not isinstance(item, CashObligation) or payments.schedule(obligation_id).obligation != item:
        raise ValueError("Payment terms differ from the outstanding obligation")
    cutoff = _temporal_point(occurred_at, "occurred_at")
    balance = payments.reconcile(as_of=cutoff).balance(obligation_id)
    if not balance.is_complete:
        raise ValueError("Payment or invoicing remains open")
    return confirm_discharge(state, obligation_id=obligation_id, occurred_at=cutoff,
                             source_id=source_id, evidence_reference=evidence_reference,
                             record_id=record_id)


def confirm_delivery_discharge(state, delivery: DeliveryObligationState, *, occurred_at,
                               record_id, source_id, evidence_reference):
    """Accept only a matching completed delivery, respecting the delivery engine's checks."""
    if not isinstance(delivery, DeliveryObligationState):
        raise TypeError("Expected DeliveryObligationState")
    item = _outstanding(state, delivery.obligation_id, delivery)
    if (not isinstance(item, PhysicalObligation) or item.quantity != delivery.contracted_quantity
            or item.quantity_unit != delivery.quantity_unit
            or (delivery.delivery_locations and item.delivery_location not in delivery.delivery_locations)):
        raise ValueError("Delivery terms differ from the outstanding obligation")
    cutoff = _temporal_point(occurred_at, "occurred_at")
    if (delivery.status != DeliveryLifecycleStatus.COMPLETED or delivery.completed_at is None
            or cutoff is None or _compare_same_precision(delivery.completed_at, cutoff, label="delivery") > 0):
        raise ValueError("Delivery is not complete at discharge")
    for record in delivery.active_records():
        if record.instrument_id != state.instrument_id or record.delivery_location != item.delivery_location:
            raise ValueError("Delivery evidence does not match the instrument and location")
        if _compare_same_precision(record.delivered_at, cutoff, label="delivery record") > 0:
            raise ValueError("Delivery evidence postdates discharge")
    return confirm_discharge(state, obligation_id=item.obligation_id, occurred_at=cutoff,
                             source_id=source_id, evidence_reference=evidence_reference,
                             record_id=record_id)

"""The delivery process, and the obligations it hands to Lifecycle and Cashflows.

:class:`DeliveryCase` follows one assignment through the steps of a physical
delivery, in order:

1. the short gives notice (a tender);
2. the clearing house assigns it to a long (an assignment);
3. the parties exchange delivery instructions and documents;
4. the seller transfers the warrant, receipt or commodity;
5. the buyer pays the invoice;
6. the case is closed.

Each step is a timestamped record and a step cannot be recorded before the
one it depends on. An agreed alternative (ADP or cash substitution) or a
failure with supplied compensation can close a case instead.

:func:`delivery_handoff` turns cases into the shared records:
:class:`~commodex.instruments.lifecycle.delivery.types.DeliveryObligationState`
for Lifecycle and invoice, substitution and compensation cash flows for
Cashflows. Futures creates no delivery or payment engine of its own.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime

from ....core.conventions.settlement.physical import PhysicalDeliveryMechanism
from ...cashflows.base import CashFlow
from ...lifecycle.delivery.types import (
    DeliveryLifecycleStatus,
    DeliveryMode,
    DeliveryObligationState,
)
from ...lifecycle.types import LifecycleMetadata
from ..base import FuturesInstrument
from ..enums import DeliveryStage, DeliveryStyle
from ..exceptions import FuturesValidationError
from .alternatives import AlternativeDelivery
from .assignment import Assignment
from .eligibility import (
    DeliverableSpec,
    DeliveryCandidate,
    EligibilityStatus,
    check_eligibility,
)
from .failures import DeliveryFailure
from .invoicing import DeliveryInvoice, invoice_cashflow
from .tender import DeliveryTender

_FIELD = {"grade": "grade", "brand": "brand", "origin": "origin", "location": "location", "day": "delivery_day"}

__all__ = ["DeliveryCase", "DeliveryHandoff", "delivery_handoff", "delivery_obligation"]

_MECHANISM = {
    DeliveryStyle.WARRANT_TRANSFER: PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
    DeliveryStyle.REGISTRY_TRANSFER: PhysicalDeliveryMechanism.BOOK_TRANSFER,
    DeliveryStyle.FULL_PERIOD: PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
    DeliveryStyle.SINGLE_WINDOW: PhysicalDeliveryMechanism.TERMINAL_TRANSFER,
}


def _aware(value, name):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
    return value


def delivery_obligation(instrument: FuturesInstrument, assignment: Assignment, *,
                        mechanism: PhysicalDeliveryMechanism | str | None = None,
                        location: str | None = None) -> DeliveryObligationState:
    """The Lifecycle delivery obligation created by ``assignment``."""
    terms = instrument.delivery_terms
    if terms is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no delivery terms")
    from ..expiry.dates import contract_dates

    dates = contract_dates(instrument)
    locations = (location,) if location else tuple(str(loc.location_id) for loc in terms.locations)
    return DeliveryObligationState(
        obligation_id=assignment.obligation_id, instrument_id=instrument.instrument_id,
        contracted_quantity=instrument.economics.quantity(assignment.contracts),
        quantity_unit=instrument.economics.size_unit,
        mode=DeliveryMode.CONTINUOUS if terms.delivery_style is DeliveryStyle.FULL_PERIOD else DeliveryMode.DISCRETE,
        mechanism=mechanism or _MECHANISM[terms.delivery_style], delivery_locations=locations,
        first_delivery_date=dates.first_delivery or terms.delivery_start,
        last_delivery_date=dates.last_delivery or terms.delivery_end)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryCase:
    instrument: FuturesInstrument
    tender: DeliveryTender
    assignment: Assignment
    instructions_at: datetime | None = None
    documents: tuple[tuple[str, datetime], ...] = ()  # (document reference, received at)
    transferred_at: datetime | None = None
    transfer_reference: str | None = None  # warrant ids, registry or vessel reference
    invoice: DeliveryInvoice | None = None
    invoice_payment_date: date | None = None
    invoiced_at: datetime | None = None  # when the invoice was issued, if recorded
    paid_at: datetime | None = None
    closed_at: datetime | None = None
    alternative: AlternativeDelivery | None = None
    failure: DeliveryFailure | None = None

    def __post_init__(self):
        if self.assignment.tender_id != self.tender.tender_id:
            raise FuturesValidationError("The assignment is for another tender")
        if self.tender.instrument.instrument_id != self.instrument.instrument_id:
            raise FuturesValidationError("The tender is for another contract")

    @property
    def obligation_id(self) -> str:
        return self.assignment.obligation_id

    @property
    def stage(self) -> DeliveryStage:
        if self.failure is not None and self.failure.compensation is None and self.closed_at is None:
            return DeliveryStage.FAILED
        if self.closed_at is not None:
            return DeliveryStage.COMPLETED
        if self.invoice is not None:
            return DeliveryStage.INVOICED
        if self.transferred_at is not None:
            return DeliveryStage.DELIVERED
        if self.instructions_at is not None:
            return DeliveryStage.TENDERED
        return DeliveryStage.ASSIGNED

    def as_known_at(self, as_of: datetime) -> DeliveryCase:
        """The case as it stood at ``as_of``: every step recorded after it is removed.

        An invoice without a recorded issue time counts from the transfer,
        which it always follows; compensation without a determination time
        counts from the failure's detection.
        """
        def by(moment):
            return moment is not None and moment <= as_of

        transferred = by(self.transferred_at)
        invoiced = self.invoice is not None and by(
            self.invoiced_at if self.invoiced_at is not None else self.transferred_at)
        failure = self.failure if self.failure is not None and by(self.failure.detected_at) else None
        if failure is not None and failure.compensation is not None and not by(
                failure.compensation.determined_at or failure.detected_at):
            failure = replace(failure, compensation=None)
        alternative = self.alternative if self.alternative is not None and by(self.alternative.agreed_at) else None
        return replace(
            self, instructions_at=self.instructions_at if by(self.instructions_at) else None,
            documents=tuple(d for d in self.documents if d[1] <= as_of),
            transferred_at=self.transferred_at if transferred else None,
            transfer_reference=self.transfer_reference if transferred else None,
            invoice=self.invoice if invoiced else None,
            invoice_payment_date=self.invoice_payment_date if invoiced else None,
            invoiced_at=self.invoiced_at if invoiced else None,
            paid_at=self.paid_at if by(self.paid_at) else None,
            closed_at=self.closed_at if by(self.closed_at) else None,
            alternative=alternative, failure=failure)

    def stage_at(self, as_of: datetime) -> DeliveryStage:
        """The stage as it stood at ``as_of``, from the recorded times."""
        return self.as_known_at(as_of).stage

    def _open(self):
        if self.closed_at is not None:
            raise FuturesValidationError(f"Delivery {self.obligation_id} is closed")
        if self.alternative is not None:
            raise FuturesValidationError(f"Delivery {self.obligation_id} was replaced by {self.alternative.kind.value}")

    def exchange_instructions(self, *, at: datetime, documents: Iterable[tuple[str, datetime]] = ()) -> DeliveryCase:
        self._open()
        _aware(at, "at")
        if at < self.assignment.assigned_at:
            raise FuturesValidationError("Instructions follow assignment")
        return replace(self, instructions_at=at, documents=(*self.documents, *tuple(documents)))

    def complete_details(self, candidate: DeliveryCandidate, *, spec: DeliverableSpec | None = None) -> DeliveryCase:
        """Supply the details a tender left pending. With ``spec``, the completed details must be eligible."""
        self._open()
        if spec is not None:
            result = check_eligibility(spec, candidate)
            if result.status is not EligibilityStatus.ELIGIBLE:
                raise FuturesValidationError(f"Delivery {self.obligation_id}: " + "; ".join(result.reasons))
        missing = [d for d in self.tender.pending_details if getattr(candidate, _FIELD[d.value]) is None]
        if missing:
            raise FuturesValidationError(f"Delivery {self.obligation_id} still needs: "
                                         + ", ".join(d.value for d in missing))
        return replace(self, tender=replace(self.tender, candidate=candidate, pending_details=()))

    def record_transfer(self, *, at: datetime, reference: str) -> DeliveryCase:
        self._open()
        if self.tender.pending_details:
            raise FuturesValidationError(
                f"Delivery {self.obligation_id} cannot transfer before its pending details are declared: "
                + ", ".join(d.value for d in self.tender.pending_details))
        if self.instructions_at is None:
            raise FuturesValidationError("The commodity is transferred after instructions are exchanged")
        if _aware(at, "at") < self.instructions_at:
            raise FuturesValidationError("The transfer cannot precede the instructions")
        if not reference.strip():
            raise FuturesValidationError("A transfer cites its warrant, registry or shipping reference")
        return replace(self, transferred_at=at, transfer_reference=reference)

    def issue_invoice(self, invoice: DeliveryInvoice, *, payment_date: date | None,
                      at: datetime | None = None) -> DeliveryCase:
        self._open()
        if invoice.obligation_id != self.obligation_id:
            raise FuturesValidationError("The invoice is for another delivery")
        if at is not None and at.tzinfo is None:
            raise FuturesValidationError("at must be timezone-aware")
        return replace(self, invoice=invoice, invoice_payment_date=payment_date, invoiced_at=at)

    def record_payment(self, *, at: datetime) -> DeliveryCase:
        self._open()
        if self.invoice is None:
            raise FuturesValidationError("Nothing is paid before the invoice is issued")
        return replace(self, paid_at=_aware(at, "at"))

    def record_alternative(self, alternative: AlternativeDelivery) -> DeliveryCase:
        self._open()
        if alternative.obligation_id != self.obligation_id:
            raise FuturesValidationError("The alternative is for another delivery")
        if self.transferred_at is not None:
            raise FuturesValidationError("The commodity has already been transferred")
        return replace(self, alternative=alternative)

    def record_failure(self, failure: DeliveryFailure) -> DeliveryCase:
        self._open()
        if failure.obligation_id != self.obligation_id:
            raise FuturesValidationError("The failure is for another delivery")
        return replace(self, failure=failure)

    def close(self, *, at: datetime) -> DeliveryCase:
        """Close the case: delivered and paid, replaced by an agreed alternative, or failed and compensated."""
        _aware(at, "at")
        if self.closed_at is not None:
            raise FuturesValidationError(f"Delivery {self.obligation_id} is already closed")
        delivered_and_paid = self.transferred_at is not None and self.paid_at is not None
        compensated = self.failure is not None and self.failure.compensation is not None
        if not (delivered_and_paid or self.alternative is not None or compensated):
            raise FuturesValidationError(
                f"Delivery {self.obligation_id} cannot close: it needs the transfer and the payment, an agreed "
                "alternative, or supplied compensation for a failure")
        return replace(self, closed_at=at)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryHandoff:
    obligations: tuple[DeliveryObligationState, ...]
    cashflows: tuple[CashFlow, ...]


def _status(case: DeliveryCase) -> DeliveryLifecycleStatus:
    if case.alternative is not None:
        return DeliveryLifecycleStatus.CANCELLED  # the exchange obligation is released
    if case.failure is not None and case.failure.kind.value == "quality_rejected":
        return DeliveryLifecycleStatus.REJECTED
    if case.closed_at is not None:
        return DeliveryLifecycleStatus.COMPLETED
    if case.transferred_at is not None:
        return DeliveryLifecycleStatus.PENDING_CONFIRMATION
    if case.instructions_at is not None:
        return DeliveryLifecycleStatus.IN_PROGRESS
    return DeliveryLifecycleStatus.SCHEDULED


def _resolution(case: DeliveryCase) -> str:
    if case.alternative is not None:
        return f"replaced_by_{case.alternative.kind.value}"
    if case.failure is not None:
        return "compensated" if case.failure.compensation is not None else "failed_unresolved"
    if case.closed_at is not None:
        return "delivered_and_paid"
    return "open"


def _metadata(case: DeliveryCase) -> LifecycleMetadata:
    """How the case stands and how it ended, so a rejected delivery shows whether it was later compensated."""
    attributes = {"delivery_stage": case.stage.value, "resolution": _resolution(case),
                  "tender_id": case.tender.tender_id, "assignment_source": case.assignment.source.value}
    if case.assignment.reference:
        attributes["clearing_reference"] = case.assignment.reference
    if case.transfer_reference:
        attributes["transfer_reference"] = case.transfer_reference
    if case.closed_at is not None:
        attributes["closed_at"] = case.closed_at.isoformat()
    if case.failure is not None:
        attributes["failure_id"] = case.failure.failure_id
        attributes["failure_kind"] = case.failure.kind.value
        if case.failure.compensation is not None:
            attributes["compensation_reference"] = case.failure.compensation.reference
            attributes["compensation_determined_by"] = case.failure.compensation.determined_by
    if case.alternative is not None:
        attributes["alternative_id"] = case.alternative.alternative_id
        attributes["agreement_reference"] = case.alternative.agreement_reference
    return LifecycleMetadata(source_type="futures.delivery", attributes=attributes)


def delivery_handoff(cases: Iterable[DeliveryCase], *, as_of: datetime | None = None) -> DeliveryHandoff:
    """Delivery obligations for Lifecycle and the cash flows for Cashflows, in case order.

    With ``as_of``, each case is handed over as it stood at that time
    (``DeliveryCase.as_known_at``); without it, as it stands now.
    """
    obligations, flows = [], []
    for case in cases:
        if as_of is not None:
            case = case.as_known_at(as_of)
        state = delivery_obligation(case.instrument, case.assignment,
                                    location=case.tender.candidate.location if case.tender.candidate else None)
        state = replace(state, status=_status(case), entitlement_transferred=case.transferred_at is not None,
                        title_transferred=case.transferred_at is not None, metadata=_metadata(case))
        obligations.append(state)
        if case.invoice is not None and case.alternative is None:
            flows.append(invoice_cashflow(case.invoice, payment_date=case.invoice_payment_date))
        if case.alternative is not None:
            flow = case.alternative.cashflow(payment_date=case.invoice_payment_date)
            if flow is not None:
                flows.append(flow)
        if case.failure is not None:
            flow = case.failure.cashflow(payment_date=case.invoice_payment_date)
            if flow is not None:
                flows.append(flow)
    return DeliveryHandoff(obligations=tuple(obligations), cashflows=tuple(flows))

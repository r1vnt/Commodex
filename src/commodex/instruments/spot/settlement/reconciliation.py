"""Settlement readiness and reconciliation of independent performance records."""

from dataclasses import dataclass
from datetime import date

from ...cashflows.settlement import ReconciliationReport, reconcile_settlements
from ...lifecycle.delivery.base import DeliveryProgress
from ...specifications.identifiers import _text
from ..contracts.commodity import references
from ..enums import PaymentMethod, SpotContractType, SettlementMethod
from ..exceptions import SpotValidationError
from ..results.pricing_result import PriceStatus
from .physical import SpotSettlement
from .payment_terms import PaymentCondition


@dataclass(frozen=True, slots=True)
class SpotReconciliation:
    plan: SpotSettlement
    delivery: DeliveryProgress
    monetary: ReconciliationReport
    payment_blocks: tuple[str, ...]
    delivery_blocks: tuple[str, ...]
    payment_complete: bool
    delivery_complete: bool
    dvp_reference: str | None

    @property
    def is_complete(self):
        return self.delivery_complete and self.payment_complete and not self.payment_blocks and not self.delivery_blocks


def reconcile_spot_settlement(plan, events=(), *, as_of_date, documents=(), dvp_reference=None, **options):
    """Use a delivery snapshot known at the cutoff and a full supplied payment history."""
    if type(as_of_date) is not date:
        raise TypeError("Supply a civil reconciliation date")
    if dvp_reference is not None:
        dvp_reference = _text(dvp_reference, "external linked settlement confirmation")
    for event in plan.events:
        for point in (event.occurred_at, event.published_at, event.recorded_at):
            if point is not None and (point if type(point) is date else point.value.date()) > as_of_date:
                raise SpotValidationError("Supply a delivery snapshot known at the cutoff")
    payments = tuple(p.obligation for p in plan.payments)
    records = tuple(e for e in events if e.event_timestamp.date() <= as_of_date
                    and (e.value_date is None or e.value_date <= as_of_date))
    if "adjustments" in options:
        options["adjustments"] = tuple(a for a in options["adjustments"] if a.effective_date <= as_of_date)
    report = reconcile_settlements(payments, records, as_of_date=as_of_date, **options)
    paid = bool(payments) and all(p.outstanding_amount == 0 for p in report.obligation_positions.values())
    progress = plan.progress
    state = plan.delivery.state
    instrument = plan.contract.instrument
    delivered = progress.cumulative_delivered - progress.cumulative_rejected >= progress.contracted_quantity
    accepted = progress.cumulative_accepted == progress.contracted_quantity
    inspected_ids = {i.inspection.delivery_id for i in plan.inspections if i.inspection.passed and not i.dispute_reference}
    inspected = delivered and all(r.delivery_id in inspected_ids for r in state.active_records())
    issued = {i.invoice_id for i in plan.invoices if i.invoice_date <= as_of_date}
    billed = bool(payments) and all(p.invoice_id in issued for p in payments)
    payment, delivery = plan.conditions.release_blocks(
        delivered=delivered, accepted=accepted, inspected=inspected, paid=paid, invoiced=billed,
        supplied_documents=references(documents, "document"), dvp_reference=dvp_reference,
    )
    invoice_required = (instrument.payment_method == PaymentMethod.INVOICE
                        or (instrument.payment_terms and instrument.payment_terms.invoicing_required))
    if invoice_required and not billed and "invoice" not in payment:
        payment += ("invoice",)
    if plan.conditions.condition == PaymentCondition.DELIVERY_VERSUS_PAYMENT:
        if not delivered:
            payment += ("delivery",)
        if not paid:
            delivery += ("payment",)
    if not payments:
        payment += ("consideration",)
    adjusted = {p.cashflow.metadata.revision.prior_cashflow_id for p in plan.payments if p.cashflow.metadata.revision}
    final = all(p.pricing.status == PriceStatus.FINAL or p.cashflow.cashflow_id in adjusted for p in plan.payments)
    title_required = (instrument.contract_type == SpotContractType.WAREHOUSE_RECEIPT or plan.delivery.terms.title
                      or instrument.settlement_terms.settlement_method == SettlementMethod.TITLE_TRANSFER)
    complete = accepted and (not title_required or state.title_transferred)
    return SpotReconciliation(plan, progress, report, payment, delivery, paid and final, complete, dvp_reference)

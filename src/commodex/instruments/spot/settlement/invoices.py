"""Periodic billing of existing consideration, retaining Cashflows invoice links."""

from dataclasses import dataclass, replace
from datetime import date

from ...cashflows.invoicing import InvoiceFinality, InvoiceType, generate_invoice_from_cashflows
from ...cashflows.identifiers import InvoiceId
from ..contracts.commodity import references
from ..exceptions import SpotValidationError
from ..results.pricing_result import PriceStatus


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceRequirement:
    invoice_id: InvoiceId
    invoice_date: date
    cashflow_ids: tuple[str, ...]
    due_date: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "invoice_id", InvoiceId(self.invoice_id))
        ids = references(self.cashflow_ids, "billing reference")
        if not ids or len(ids) != len(set(ids)):
            raise SpotValidationError("Select distinct cashflows for each invoice")
        object.__setattr__(self, "cashflow_ids", ids)
        if type(self.invoice_date) is not date or (self.due_date is not None and type(self.due_date) is not date):
            raise TypeError("Expected civil invoice and due dates")


def issue_invoices(plan, requirements, **options):
    """Apply an externally supplied schedule. Return a new plan with linked cashflows."""
    payments = {item.cashflow.cashflow_id: item for item in plan.payments}
    invoices = list(plan.invoices)
    parties = plan.contract.parties
    for req in requirements:
        if any(inv.invoice_id == req.invoice_id for inv in invoices):
            raise SpotValidationError("Duplicate invoice ID")
        selected = []
        for key in req.cashflow_ids:
            if key not in payments or payments[key].cashflow.metadata.invoice_reference:
                raise SpotValidationError("Unknown or already invoiced consideration")
            selected.append(payments[key])
        provisional = any(p.pricing.status == PriceStatus.PROVISIONAL for p in selected)
        dates = {p.cashflow.effective_payment_date for p in selected} - {None}
        if len(dates) > 1 or (req.due_date and dates and req.due_date not in dates):
            raise SpotValidationError("Billing cannot change a payment deadline")
        result = generate_invoice_from_cashflows(
            tuple(p.cashflow for p in selected), invoice_id=req.invoice_id,
            seller=parties.seller, buyer=parties.buyer, invoice_date=req.invoice_date,
            due_date=req.due_date or next(iter(dates), None),
            invoice_type=InvoiceType.PROVISIONAL if provisional else InvoiceType.FINAL,
            finality=InvoiceFinality.PROVISIONAL if provisional else InvoiceFinality.FINAL, **options,
        )
        invoices.append(result.invoice)
        for flow in result.linked_cashflows:
            payments[flow.cashflow_id] = replace(payments[flow.cashflow_id], cashflow=flow)
    return replace(plan, payments=tuple(payments.values()), invoices=tuple(invoices))

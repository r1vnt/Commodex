"""Generate payments from one determination without re-reading providers."""

from ..exceptions import SpotValidationError
from ..results.pricing_result import PriceStatus
from ..settlement.final import _adjustment_from_price
from ..settlement.monetary import _payment_from_price
from ..settlement.provisional import _provisional_from_price


def resolve_payments(contract, pricing, existing, *, prefix, payment_id, provisional_percentage, paid):
    if not pricing or pricing.settlement_amount is None or not pricing.is_resolved:
        return existing
    due = contract.instrument.dates.payment_due_date
    if existing:
        if existing[-1].pricing == pricing:
            return existing
        if len(existing) != 1 or existing[0].pricing.status != PriceStatus.PROVISIONAL or pricing.status != PriceStatus.FINAL:
            raise SpotValidationError("Conflicting payment determination requires a revision")
        adjustment, _ = _adjustment_from_price(existing[0], pricing, f"{prefix}:adjustment",
                                               f"{prefix}:true-up", due, paid)
        return (*existing, adjustment)
    identifiers = (f"{prefix}:cashflow", payment_id or f"{prefix}:payment", due)
    if pricing.status == PriceStatus.PROVISIONAL:
        return (_provisional_from_price(contract, pricing, *identifiers, provisional_percentage),)
    return (_payment_from_price(contract, pricing, *identifiers),)

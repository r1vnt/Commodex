"""Contractual allocations over Calendar partitions or supplied cargo windows."""

from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from ....core.calendar.periods.decomposition import decompose_period
from ....core.calendar.periods.types import PricingPeriod
from ..exceptions import ForwardValidationError
from ..references import InstrumentReference
from ..terms import ForwardPricingTerms, ForwardQuantityTerms
from .delivery_periods import delivery_dates
from .effective_dates import ForwardPeriods

if TYPE_CHECKING:
    from ...cashflows.base import CashFlow
    from ..contracts.outright import ContractDetermination
    from ..types import InstrumentObligation


class StripSettlement(StrEnum):
    INDIVIDUAL = "individual"
    CONSOLIDATED = "consolidated"


@dataclass(frozen=True, slots=True, kw_only=True)
class StripAllocation:
    quantity_terms: ForwardQuantityTerms
    pricing_terms: ForwardPricingTerms
    child_id: str | None = None
    periods: ForwardPeriods | None = None
    maturity_date: date | None = None


def generate_strip(strip_id, template, *, allocations, period: PricingPeriod | None = None,
                   frequency="monthly", resolution=None, child_periods=None, partial_policy="preserve",
                   allow_gaps=False, allow_overlaps=False, settlement_mode=StripSettlement.INDIVIDUAL):
    """Supply one allocation per slot or a callable of the resolved period.

    None marks an explicitly omitted slot. Child IDs retain their original slot
    number. Unspecified milestones inherit the template's agreed dates.
    """
    from ..base import ForwardStrip

    parent = period or template.periods.delivery
    if not isinstance(parent, PricingPeriod) or parent.purpose != "delivery":
        raise ForwardValidationError("Expected a resolved delivery period")
    if template.periods.delivery not in (None, parent):
        raise ForwardValidationError("Parent differs from booked delivery")
    start, end = delivery_dates(parent)
    if (template.delivery_terms.delivery_start not in (None, start)
            or template.delivery_terms.delivery_end not in (None, end)):
        raise ForwardValidationError("Parent differs from contractual delivery dates")
    if child_periods is None:
        slots = decompose_period(parent, frequency=frequency, resolution=resolution,
                                 partial_policy=partial_policy, return_result=True).components
    else:
        slots = tuple(child_periods)
    terms = tuple(map(allocations, slots)) if callable(allocations) else tuple(allocations)
    if len(terms) != len(slots):
        raise ForwardValidationError("Supply explicit allocations for each period")
    children = []
    for index, (slot, allocation) in enumerate(zip(slots, terms), 1):
        if allocation is None and allow_gaps:
            continue
        if not isinstance(slot, PricingPeriod) or not isinstance(allocation, StripAllocation):
            raise ForwardValidationError("Missing or invalid child allocation")
        if allocation.periods and allocation.periods.delivery not in (None, slot):
            raise ForwardValidationError("Allocation conflicts with Calendar partition")
        child_id = allocation.child_id if allocation.child_id is not None else f"{strip_id}:{index}"
        if child_id == template.instrument_id:
            raise ForwardValidationError("Parent cannot be its own strip member")
        children.append(replace(
            template, instrument_id=child_id,
            contract_id=f"{template.contract_id}:{strip_id}:{index}" if template.contract_id else None,
            periods=replace(allocation.periods or template.periods, delivery=slot),
            delivery_terms=replace(template.delivery_terms, delivery_start=None, delivery_end=None),
            pricing_terms=allocation.pricing_terms, quantity_terms=allocation.quantity_terms,
            maturity_date=allocation.maturity_date or template.maturity_date,
        ))
    return ForwardStrip(strip_id=strip_id, forwards=tuple(children), parent_period=parent,
                        parent_reference=InstrumentReference(instrument_id=template.instrument_id,
                                                             version=template.version), allow_gaps=allow_gaps,
                        allow_overlaps=allow_overlaps, settlement_mode=settlement_mode)


@dataclass(frozen=True, slots=True)
class StripSettlementResult:
    determinations: tuple["ContractDetermination", ...]
    obligations: tuple["InstrumentObligation", ...]
    cashflows: tuple["CashFlow", ...]


def settle_strip(strip, context, *, buyer, seller, direction, payment_date=None,
                 contract_terms=None, inputs=None):
    """Project active children. Consolidation requires one compatible, resolved balance."""
    from ...spot.contracts import BilateralTerms
    from ..context import ForwardContext
    from ..contracts.outright import ForwardContract
    from ..settlement.cash import payment_transfer, signed_transfer
    from ..settlement.physical import delivery_obligation

    if not isinstance(context, ForwardContext) or context.as_of is None:
        raise ForwardValidationError("Supply a settlement cutoff")
    parties = BilateralTerms(buyer=buyer, seller=seller)
    children = strip.active_forwards
    contract_terms, inputs = contract_terms or {}, inputs or {}
    if (set(inputs) | set(contract_terms)).difference(f.instrument_id for f in children):
        raise ForwardValidationError("Unknown or cancelled settlement member")
    results, obligations, flows = [], [], []
    consolidated = strip.settlement_mode == StripSettlement.CONSOLIDATED
    common = None
    total = None
    for child in children:
        key = child.instrument_id
        contract = ForwardContract(instrument=child, direction=direction, **contract_terms.get(key, {}))
        dates = child.periods.payment_dates
        due = payment_date if payment_date is not None else (dates[0] if dates else None)
        if type(due) is not date or (dates and dates != (due,)):
            raise ForwardValidationError("Each child requires one agreed payment date")
        result = contract.resolve(context, **inputs.get(key, {}))
        results.append(result)
        if not result.active:
            continue
        prefix = f"{child.contract_id or key}:{child.version}"
        if not contract.financial and result.delivery_quantity:
            obligations.append(delivery_obligation(result, parties, prefix))
        if result.balance is None:
            continue
        if consolidated:
            terms = (due, contract.direction, contract.financial, result.balance.currency,
                     child.get_settlement_definition().convention_reference)
            if common is not None and common != terms:
                raise ForwardValidationError("Incompatible consolidated settlement terms")
            common = terms
            total = result.balance if total is None else total + result.balance
        elif result.balance.amount:
            obligation, flow = payment_transfer(result, parties, prefix, due)
            obligations.append(obligation)
            flows.append(flow)
    if total is not None and total.amount and all(r.is_resolved for r in results):
        due, side, financial, _, convention = common
        obligation, flow = signed_transfer(total, parties, f"{strip.strip_id}:{strip.revision}",
                                           due, side, financial, strip.strip_id, convention)
        obligations.append(obligation)
        flows.append(flow)
    return StripSettlementResult(tuple(results), tuple(obligations), tuple(flows))

"""Payoff outcomes from the seller's perspective, with no settlement side effects."""

from ...payoffs.results.entitlement import EntitlementResultComponent
from ...payoffs.results.monetary import MonetaryResultComponent
from ...payoffs.results.physical import PhysicalResultComponent


def generate_payoffs(result):
    """Keep delivery separate from consideration and preserve incremental true-ups."""
    components = []
    delivery = result.delivery
    if delivery:
        state = delivery.state
        terms = dict(component_id=state.obligation_id, quantity=state.contracted_quantity,
                     unit=state.quantity_unit)
        location = delivery.locations.commercial.location_id
        if delivery.entitlement_reference:
            components.append(EntitlementResultComponent(
                **terms, entitlement_reference=delivery.entitlement_reference,
                registry_reference=location if delivery.receiving_account else None,
            ))
        elif state.mode != "entitlement":
            components.append(PhysicalResultComponent(
                **terms, commodity_reference=result.instrument.commodity.commodity_id,
                delivery_location=location, quality_grade=delivery.grade_id,
            ))
    for payment in result.payments:
        flow = payment.cashflow
        amount = flow.amount.value
        if flow.payer == payment.contract.parties.seller:
            amount = amount.copy_negate()
        components.append(MonetaryResultComponent(
            component_id=flow.obligation_id, amount=amount, currency=flow.currency,
            payment_timing_reference=flow.cashflow_id,
        ))
    if not result.payments and result.pricing and result.pricing.settlement_amount is not None:
        # A determined amount can precede a party binding or payment instructions.
        money = result.pricing.settlement_amount
        instrument = result.instrument
        components.append(MonetaryResultComponent(
            component_id=f"{instrument.instrument_id}:{instrument.version}:consideration",
            amount=money.amount, currency=money.currency,
        ))
    return tuple(components)

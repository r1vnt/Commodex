"""Scheduled milestones reference existing obligations. They never confirm performance."""

from ...lifecycle.events.factory import create_scheduled_event
from ...lifecycle.types import LifecycleWindow


def generate_lifecycle(result):
    """Return scheduled events in contractual groups, retaining date/time precision."""
    from ..pricing.formula import get_fixings

    instrument = result.instrument
    if not instrument:
        return ()
    dates = instrument.dates
    prefix = f"{instrument.contract_id or instrument.instrument_id}:{instrument.version}"
    events = []

    def schedule(kind, when, key, *, window=None, **payload):
        if when is not None:
            events.append(create_scheduled_event(
                instrument_id=instrument.instrument_id, event_type=kind, scheduled_at=when,
                event_id=f"{prefix}:{kind}:{key}", specification_version=instrument.specification.version,
                payload=payload, window=window,
            ))

    schedule("contract_formation", dates.execution_timestamp or dates.trade_date, "trade",
             effective_date=dates.contract_effective_date.isoformat() if dates.contract_effective_date else None)
    schedule("nomination_deadline", dates.nomination_deadline, "nomination")
    if dates.pricing_period:
        schedule("pricing_start", dates.pricing_period.start, "pricing")
        schedule("pricing_end", dates.pricing_period.end, "pricing")
    for fixing in get_fixings(instrument.pricing_terms):
        key = fixing.key
        window = None
        when = key.observation_date or key.instant
        if key.window:
            window = LifecycleWindow(window_id=f"{prefix}:window:{fixing.name}", window_type="fixing",
                                     start=key.window.start, end=key.window.end, end_boundary="exclusive")
            when = window.start
        schedule("fixing", when, fixing.name, requirement_id=fixing.name, window=window)
        schedule("benchmark_publication", fixing.publication, fixing.name, requirement_id=fixing.name)
    schedule("price_determination", dates.price_determination_date, "pricing")
    delivery = result.delivery
    link = {"obligation_id": delivery.state.obligation_id} if delivery else {}
    start, end = dates.delivery_commencement, dates.delivery_completion
    if delivery and delivery.instalment_id:
        start, end = delivery.state.first_delivery_date, delivery.state.last_delivery_date
        prefix += f":{delivery.instalment_id}"
    schedule("delivery_start", start, "start", **link)
    schedule("delivery_end", end, "end", **link)
    for milestone in ("inspection", "acceptance", "title_transfer", "risk_transfer"):
        details = dict(link, milestone=milestone)
        if milestone == "title_transfer" and delivery and delivery.title_reference:
            details["title_reference"] = delivery.title_reference
        schedule("physical_settlement", getattr(dates, milestone + "_date"), milestone, **details)
    provisional = result.pricing and result.pricing.status == "provisional"
    schedule("provisional_invoice" if provisional else "final_invoice", dates.invoice_date, "invoice")
    for flow in result.cashflows:
        schedule("payment_due", flow.payment_date, flow.cashflow_id,
                 obligation_id=flow.obligation_id, cashflow_id=flow.cashflow_id)
    if not result.cashflows:
        schedule("payment_due", dates.payment_due_date, "pending")
    return tuple(events)

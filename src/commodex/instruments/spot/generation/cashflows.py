"""Payment schedules retain the cashflow identity and unsigned amount due."""

from ...cashflows.schedules.base import (
    CashFlowSchedule, PaymentConventionKind, ScheduleDateBundle, ScheduledCashFlowEntry,
)
from ..exceptions import MissingSpotInputError, SpotValidationError


def generate_cashflows(result):
    return result.cashflows


def generate_payment_schedule(result, *, convention_kind=None) -> CashFlowSchedule:
    """Supply a convention explicitly for conditions without a Cashflows equivalent."""
    instrument = result.instrument
    if instrument is None:
        raise MissingSpotInputError("Payment schedule requires a validated definition")
    kind = convention_kind
    convention = result.date_resolution and result.date_resolution.convention
    rule = convention and convention.payment_rule
    if rule:
        if kind is not None and kind != rule.convention:
            raise SpotValidationError("Schedule conflicts with the resolved payment convention")
        kind = rule.convention
    if kind is None and result.settlement:
        kind = {
            "advance": "in_advance", "against_delivery": "on_delivery",
            "delivery_versus_payment": "on_delivery", "after_delivery": "in_arrears",
            "documents": "against_documents", "acceptance": "on_acceptance",
        }.get(result.settlement.conditions.condition)
    if kind is None and instrument.payment_method == "deferred":
        kind = "deferred"
    if kind is None and result.payments:
        raise MissingSpotInputError("Supply the applicable payment convention_kind")
    entries = []
    for index, payment in enumerate(result.payments):
        flow = payment.cashflow
        dates = payment.contract.instrument.dates
        entries.append(ScheduledCashFlowEntry(
            entry_id=flow.cashflow_id, period_index=index, amount=flow.amount.value,
            convention_kind=PaymentConventionKind(kind), label=flow.obligation_id,
            dates=ScheduleDateBundle(
                trade_date=dates.trade_date, effective_date=dates.contract_effective_date,
                determination_date=dates.price_determination_date, invoice_date=dates.invoice_date,
                adjusted_payment_date=flow.payment_date, trigger=rule.trigger if rule else None,
            ),
        ))
    prefix = instrument.contract_id or instrument.instrument_id
    schedule_id = f"{prefix}:{instrument.version}:payments"
    if result.delivery and result.delivery.instalment_id:
        schedule_id += f":{result.delivery.instalment_id}"
    return CashFlowSchedule(schedule_id=schedule_id, entries=tuple(entries))

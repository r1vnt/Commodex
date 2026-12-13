"""Replay event evidence independently for each obligation."""

from datetime import date
from decimal import Decimal, Inexact, localcontext

from ..base import _compare_temporal_for_query
from ..enums import LifecycleEventStatus, LifecycleEventType as Event
from ..events.base import assert_event_occurred, is_scheduled_event
from .entitlement import PhysicalDischargeMode
from .types import (
    CashObligation, DocumentaryRequirement, FinalObligationKind, LinkedObligation,
    Obligation, ObligationAction, ObligationStatus as Status, PhysicalObligation,
    RequiredObligationSpec, SettlementObligation,
)


def _check_identity(link, event):
    if event.instrument_id != link.instrument_id:
        raise ValueError("Event belongs to another instrument")
    data = event.payload
    if data.get("obligation_id") not in (None, link.obligation_id):
        raise ValueError("Event identifies another obligation")
    if data.get("obligation_ids") and link.obligation_id not in data["obligation_ids"]:
        raise ValueError("Event does not cover this obligation")
    if isinstance(link.obligation, SettlementObligation) and data.get("contract_id") not in (
        None, link.obligation.contract_id
    ):
        raise ValueError("Event belongs to another contract")


def _check_performance(link, action, residual):
    item, event = link.obligation, action.event
    data = event.payload
    kind = event.event_type
    if isinstance(item, DocumentaryRequirement):
        if data.get("document_category") != item.document_type or not data.get("document_id"):
            raise ValueError("Missing or mismatched documentary evidence")
    elif isinstance(item, RequiredObligationSpec):
        if kind != Event.POSITION_CREATION:
            raise ValueError("Expected confirmed position creation")
    elif isinstance(item, CashObligation):
        if kind not in (Event.PAYMENT_RECEIVED, Event.DISCHARGE):
            raise ValueError("Expected payment confirmation or discharge")
        if data.get("payment_event_kind") == "refund_confirmed":
            raise ValueError("A refund cannot discharge the original payment")
        if data.get("payment_event_kind") == "partial_payment" and action.status == Status.DISCHARGED:
            raise ValueError("A partial payment cannot confirm full discharge")
        if data.get("currency") not in (None, item.currency):
            raise ValueError("Payment currency mismatch")
        if data.get("amount") not in (None, action.value):
            raise ValueError("Confirmed amount differs from discharge")
    else:
        if kind not in (Event.DISCHARGE, Event.PHYSICAL_SETTLEMENT, Event.DELIVERY_END,
                        Event.PARTIAL_DELIVERY):
            raise ValueError("Expected physical performance evidence")
        if kind in (Event.DELIVERY_END, Event.PARTIAL_DELIVERY) and action.status == Status.DISCHARGED:
            if data.get("outstanding_quantity") != 0:
                raise ValueError("Delivery milestone alone cannot confirm full discharge")
        if data.get("quantity_unit") not in (None, item.quantity_unit):
            raise ValueError("Reported delivery balance must use the obligation unit")
        if link.mechanism and link.mechanism.discharge_mode == PhysicalDischargeMode.ENTITLEMENT_OR_TITLE_TRANSFER:
            if not data.get("entitlement_reference"):
                raise ValueError("Missing entitlement transfer reference")
    if residual is None:
        if action.value is not None or action.status == Status.PARTIALLY_DISCHARGED:
            raise ValueError("Cannot partially discharge an indivisible obligation")
        return None
    if action.value is None or action.value > residual:
        raise ValueError("Discharge must be within the outstanding balance")
    with localcontext() as context:
        context.traps[Inexact] = True
        remaining = residual - action.value
    if (remaining == 0) != (action.status == Status.DISCHARGED):
        raise ValueError("Discharge type does not match the remaining balance")
    if isinstance(item, PhysicalObligation) and data.get("outstanding_quantity") not in (None, remaining):
        raise ValueError("Reported physical balance differs from discharge")
    return remaining


def validate_link(link):
    item = link.obligation
    if not isinstance(item, Obligation) or type(link.due_date) is not date:
        raise TypeError("Expected Core obligation terms and a civil due date")
    if isinstance(item, SettlementObligation) and (
        item.obligation_id != link.obligation_id or item.due_date != link.due_date
    ):
        raise ValueError("Obligation identity or due date conflicts with Core")
    if isinstance(item, RequiredObligationSpec):
        if item.kind != FinalObligationKind.FUTURES_POSITION_CREATION:
            raise ValueError("Use concrete Core obligations for cash and physical terms")
        if item.conditional and not link.condition_id:
            raise ValueError("Conditional requirement needs a condition ID")
    if link.mechanism and not isinstance(item, PhysicalObligation):
        raise ValueError("Only physical obligations select a delivery mechanism")
    assert_event_occurred(link.origin)
    if is_scheduled_event(link.origin):
        raise ValueError("A scheduled event cannot establish actual obligations")
    _check_identity(link, link.origin)
    status = Status.CONTINGENT if link.condition_id else Status.PENDING
    residual = getattr(item, "amount", getattr(item, "quantity", None))
    previous = link.origin.occurred_at
    seen = {link.origin.event_id}
    for action in link.actions:
        if not isinstance(action, ObligationAction):
            raise TypeError("Expected ObligationAction")
        event, target = action.event, action.status
        _check_identity(link, event)
        if event.event_id in seen:
            raise ValueError("Duplicate event evidence")
        seen.add(event.event_id)
        if status.resolved:
            raise ValueError("Obligation already resolved")
        if event.occurred_at is None or _compare_temporal_for_query(event.occurred_at, previous) < 0:
            raise ValueError("Expected chronological occurrence evidence")
        previous = event.occurred_at
        if is_scheduled_event(event):
            raise ValueError("A scheduled event cannot establish performance")
        if not (target == Status.FAILED and event.status == LifecycleEventStatus.FAILED):
            assert_event_occurred(event)
        if target not in (Status.DISCHARGED, Status.PARTIALLY_DISCHARGED) and action.value is not None:
            raise ValueError("Only performance events carry discharge values")
        if target in (Status.WAIVED, Status.CANCELLED):
            if not action.rule_reference:
                raise ValueError("Explicit contractual rule required")
            residual = Decimal(0) if residual is not None else None
        elif target == Status.PENDING:
            if status != Status.CONTINGENT or action.rule_reference != link.condition_id:
                raise ValueError("Condition does not match contingent obligation")
        elif status == Status.CONTINGENT:
            raise ValueError("Unresolved contingency")
        elif target in (Status.DISCHARGED, Status.PARTIALLY_DISCHARGED):
            residual = _check_performance(link, action, residual)
        elif target not in (Status.DISPUTED, Status.FAILED):
            raise ValueError("Unsupported obligation transition")
        status = target
    point = link.as_of or previous
    day = point if type(point) is date else point.value.date()
    if status in (Status.PENDING, Status.PARTIALLY_DISCHARGED):
        if day > link.due_date:
            status = Status.OVERDUE
        elif day == link.due_date and status == Status.PENDING:
            status = Status.DUE
    return status, residual


def validate_obligations(state):
    seen = set()
    performance = set()
    for link in state.obligations:
        if not isinstance(link, LinkedObligation) or link.instrument_id != state.instrument_id:
            raise ValueError("Expected linked obligations for the same instrument")
        if link.obligation_id in seen:
            raise ValueError("Duplicate obligation ID")
        if link.as_of is not None:
            raise ValueError("Historical views cannot replace obligation history")
        for action in link.actions:
            if action.status not in (Status.DISCHARGED, Status.PARTIALLY_DISCHARGED):
                continue
            if action.event.event_id in performance:
                raise ValueError("Duplicate discharge evidence across obligations")
            performance.add(action.event.event_id)
        seen.add(link.obligation_id)

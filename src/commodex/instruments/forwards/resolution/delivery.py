"""Resolve the original delivery requirement of a physical forward.

This is the contractual requirement only. Actual physical outcomes
(nominations, meter readings, deliveries) come from external systems and are
tracked by the delivery ledgers, not overwritten here.
"""

from __future__ import annotations

from ..exposure.delivery_exposure import delivery_exposures
from ..results.delivery_result import DeliveryAllocation, ForwardDeliveryResult
from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind


def _schedule(state, quantity) -> tuple[DeliveryAllocation, ...]:
    terms = state.contract.instrument.delivery_terms
    if quantity is None or terms.delivery_start is None or terms.delivery_end is None:
        return ()
    schedules = {state.contract.instrument.instrument_id: state.inputs.schedule} if state.inputs.schedule else None
    records = delivery_exposures(state.contract, schedules=schedules, calendar=state.inputs.calendar)
    return tuple(DeliveryAllocation(month=f"{r.delivery_start:%Y-%m}", start=r.delivery_start, end=r.delivery_end,
                                    quantity=r.quantity.magnitude) for r in records)


def resolve_delivery(state) -> ForwardDeliveryResult:
    contract = state.contract
    terms = contract.instrument.delivery_terms
    if contract.financial:
        return ForwardDeliveryResult(status=ComponentStatus.NOT_APPLICABLE, physical=False)
    quantity = state.quantities.payable
    outstanding = [m for m in state.flexibility.outstanding if m in ("delivery_date", "location", "grade")]
    if quantity is None:
        outstanding.append("quantity")
    requirements = tuple(Requirement(requirement_id=f"delivery:{name}", component="delivery",
                                     kind=RequirementKind.ELECTION if name != "quantity" else RequirementKind.INPUT,
                                     leg_id=state.leg_id, description=f"Delivery awaits the {name.replace('_', ' ')}")
                         for name in outstanding)
    if not outstanding:
        status = ComponentStatus.RESOLVED
    elif terms.delivery_start is not None or quantity is not None:
        status = ComponentStatus.PARTIAL
    else:
        status = ComponentStatus.UNRESOLVED
    return ForwardDeliveryResult(
        status=status, physical=True, delivery_start=terms.delivery_start, delivery_end=terms.delivery_end,
        delivery_date=state.inputs.delivery_date, location=state.location, grade=state.grade,
        signed_quantity=None if quantity is None else contract.direction.sign * quantity,
        schedule=_schedule(state, quantity) if not state.inputs.delivery_date else (),
        requirements=requirements, actuals=state.actuals if state.actuals.reported else None,
    )


__all__ = ["resolve_delivery"]

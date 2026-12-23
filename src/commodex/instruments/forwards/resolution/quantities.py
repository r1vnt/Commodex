"""Resolve contractual quantities: contracted, bounds, elected, payable and delivered."""

from __future__ import annotations

from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ..exceptions import ForwardValidationError
from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind
from ..results.quantity_result import ForwardQuantityResult


def resolve_quantities(state) -> ForwardQuantityResult:
    contract, inputs = state.contract, state.inputs
    definition = contract.instrument.get_quantity_definition()
    bounds = contract.choices.quantity_range if contract.choices else None
    fixed = definition.basis == "fixed" and not bounds
    contracted = definition.quantity if definition.quantity is not None else None
    minimum, maximum = (bounds if bounds else (contracted, contracted) if fixed else (None, None))
    delivered = None
    if inputs.delivered_quantity is not None:
        delivered = _exact_decimal(inputs.delivered_quantity, "delivered quantity")
        if delivered < 0:
            raise ForwardValidationError("Delivered quantity cannot be negative")
    actuals = state.actuals
    if delivered is None:
        delivered = actuals.delivered if actuals.delivered is not None else actuals.measured
    payable = state.elected_quantity
    requirements = []
    if payable is None:
        kind = RequirementKind.ELECTION if bounds else RequirementKind.MEASUREMENT
        requirements.append(Requirement(
            requirement_id="quantity", component="quantities", kind=kind, leg_id=state.leg_id,
            description="Awaiting the quantity election" if bounds else "Awaiting the determined quantity"))
    if payable is not None:
        status = ComponentStatus.RESOLVED
    elif minimum is not None or maximum is not None or contracted is not None:
        status = ComponentStatus.PARTIAL
    else:
        status = ComponentStatus.UNRESOLVED
    return ForwardQuantityResult(
        status=status, unit=definition.unit, contracted=contracted, minimum=minimum, maximum=maximum,
        elected=inputs.quantity if bounds and inputs.quantity is not None else None,
        payable=Decimal(payable) if payable is not None else None, delivered=delivered,
        requirements=tuple(requirements),
    )


__all__ = ["resolve_quantities"]

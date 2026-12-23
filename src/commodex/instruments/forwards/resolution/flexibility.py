"""Resolve the contractual elections of a forward.

The contract's own election check is the single source of truth: an
ineligible election raises, a missing one stays outstanding. Optimal
election strategies are not chosen here.
"""

from __future__ import annotations

from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind
from ..results.quantity_result import ForwardFlexibilityResult

_KINDS = {"quantity": "quantity_range", "location": "locations", "grade": "grades"}


def granted_elections(contract) -> tuple[str, ...]:
    granted = []
    if contract.delivery_window is not None:
        granted.append("delivery_date")
    if contract.choices is not None:
        granted.extend(key for key, attribute in _KINDS.items() if getattr(contract.choices, attribute))
    if contract.instrument.pricing_terms.parameters.get("forward_election"):
        granted.append("price")
    return tuple(granted)


def resolve_flexibility(state) -> ForwardFlexibilityResult:
    contract, inputs = state.contract, state.inputs
    missing: list[str] = []
    supplied_quantity = inputs.quantity if inputs.quantity is not None else getattr(state, "provider_quantity", None)
    quantity, location, grade = contract._elections(supplied_quantity, inputs.delivery_date, inputs.location,
                                                    inputs.grade, missing)
    state.elected_quantity, state.location, state.grade = quantity, location, grade
    granted = granted_elections(contract)
    supplied = {"quantity": inputs.quantity, "delivery_date": inputs.delivery_date, "location": inputs.location,
                "grade": inputs.grade}
    elected = {k: v for k, v in supplied.items() if v is not None and k in granted}
    if "price" in granted and inputs.elections:
        elected["price"] = tuple(inputs.elections)
    outstanding = tuple(m for m in missing if m in granted)
    requirements = tuple(Requirement(requirement_id=f"election:{name}", component="flexibility",
                                     kind=RequirementKind.ELECTION, leg_id=state.leg_id,
                                     description=f"Awaiting the {name.replace('_', ' ')} election")
                         for name in outstanding)
    if not granted:
        status = ComponentStatus.NOT_APPLICABLE
    elif outstanding:
        status = ComponentStatus.PARTIAL if elected else ComponentStatus.UNRESOLVED
    else:
        status = ComponentStatus.RESOLVED
    return ForwardFlexibilityResult(status=status, granted=granted, elected=elected, outstanding=outstanding,
                                    requirements=requirements)


__all__ = ["granted_elections", "resolve_flexibility"]

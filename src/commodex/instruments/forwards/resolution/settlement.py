"""Resolve the contractual settlement amount from the contract's own determination."""

from __future__ import annotations

from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind
from ..results.settlement_result import ForwardSettlementResult


def resolve_settlement(state) -> ForwardSettlementResult:
    contract, determination = state.contract, state.determination
    definition = contract.instrument.get_settlement_definition()
    payment_dates = state.periods.payment_dates
    payment_date = payment_dates[0] if len(payment_dates) == 1 else None
    requirements = []
    for name in determination.outstanding:
        if name.startswith("fx:"):
            requirements.append(Requirement(requirement_id=name, component="settlement",
                                            kind=RequirementKind.FX_FIXING, leg_id=state.leg_id,
                                            description=f"Awaiting the contractual {name[3:]} FX fixing"))
    if determination.active is None:
        for name in determination.outstanding:
            requirements.append(Requirement(requirement_id=f"condition:{name}", component="settlement",
                                            kind=RequirementKind.CONDITION, leg_id=state.leg_id,
                                            description=f"Awaiting confirmation of condition {name}"))
    if determination.active is False:
        status = ComponentStatus.INACTIVE
    elif determination.balance is not None:
        status = ComponentStatus.RESOLVED
    elif determination.price is not None and not determination.price.outstanding:
        status = ComponentStatus.PARTIAL  # priced, but e.g. the FX fixing or reference is still open
    else:
        status = ComponentStatus.UNRESOLVED
    return ForwardSettlementResult(
        status=status, method=str(definition.settlement_method) if definition.settlement_method else None,
        settlement_currency=contract.currency, consideration=determination.consideration,
        balance=determination.balance, payment_date=payment_date, requirements=tuple(requirements),
    )


__all__ = ["resolve_settlement"]

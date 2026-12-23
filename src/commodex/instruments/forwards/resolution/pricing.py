"""Resolve contractual pricing independently of quantity and settlement.

Fixed parts of the price (a fixed price, a differential) are reported as
soon as the terms state them; floating parts are reported fixing by fixing.
The full quotation comes from the contract's own determination, so every
formula still runs through the existing Payoffs-based price resolution.
"""

from __future__ import annotations

import json
from decimal import Decimal

from ...spot.pricing.formula import PriceFixing
from ..results.diagnostics import ComponentStatus, Requirement, RequirementKind
from ..results.pricing_result import ForwardPricingResult
from .dates import fixing_date, split_fixings


def known_differential(terms) -> Decimal | None:
    """The contractual differential: stated on the terms, or the constant of a differential-price expression."""
    if terms.differential is not None:
        return terms.differential
    if terms.parameters.get("pricing_method") != "differential":
        return None
    raw = terms.parameters.get("spot_expression")
    try:
        expression = (json.loads(raw) if isinstance(raw, str) else raw or {}).get("expression", {})
    except (TypeError, ValueError, AttributeError):
        return None
    if expression.get("type") != "add":
        return None
    constants = [Decimal(str(o["value"])) for o in expression.get("operands", ()) if o.get("type") == "constant"]
    return sum(constants, Decimal(0)) if constants else None


def _resolved(result) -> bool:
    return result is not None and not result.outstanding and result.unit_price is not None


def resolve_pricing(state) -> ForwardPricingResult:
    contract, inputs = state.contract, state.inputs
    terms = contract.instrument.pricing_terms
    observed, pending = split_fixings(state.fixings, inputs.observations, state.cutoff)
    state.observed_fixings = tuple(f.name for f in observed)
    determination = state.determination
    price = determination.price if determination is not None else None
    reference = determination.reference if determination is not None else None
    requirements = [Requirement(requirement_id=f"fixing:{f.name}", component="pricing",
                                kind=RequirementKind.OBSERVATION, leg_id=state.leg_id, due=fixing_date(f),
                                description=f"Awaiting the {f.reference.observable_id} fixing")
                    for f in pending if isinstance(f, PriceFixing)]
    outstanding = determination.outstanding if determination is not None else ()
    if "price_setting" in outstanding or "price_setting_date" in outstanding:
        requirements.append(Requirement(
            requirement_id="price_setting", component="pricing", kind=RequirementKind.EVENT, leg_id=state.leg_id,
            due=contract.price_setting_date or contract.instrument.periods.final_price_determination,
            description="The contractual price determination date has not been reached"))
    price_open = "price" in state.flexibility.outstanding
    unit_price = price.unit_price if _resolved(price) else None
    settlement_price = reference.unit_price if _resolved(reference) else None
    if unit_price is None and terms.fixed_price is not None and not state.fixings and not price_open:
        unit_price = terms.fixed_price
    differential = known_differential(terms)
    financial_done = not contract.financial or settlement_price is not None
    if unit_price is not None and financial_done and not pending:
        status = ComponentStatus.RESOLVED
    elif observed or unit_price is not None or differential is not None or terms.fixed_price is not None:
        status = ComponentStatus.PARTIAL
    else:
        status = ComponentStatus.UNRESOLVED
    return ForwardPricingResult(
        status=status, currency=terms.currency, quotation_unit=terms.quotation_unit, fixed_price=terms.fixed_price,
        differential=differential, observed_fixings=tuple(f.name for f in observed),
        pending_fixings=tuple(f.name for f in pending), unit_price=unit_price, settlement_price=settlement_price,
        provisional=bool(inputs.provisional), price=price, reference=reference, requirements=tuple(requirements),
    )


__all__ = ["known_differential", "resolve_pricing"]

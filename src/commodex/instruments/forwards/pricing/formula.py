"""Compose independently resolved price rules through allowlisted Payoffs expressions."""

import json
from dataclasses import replace

from ....core.calendar.types import UTCTimestamp
from ...cashflows.money import _exact_decimal
from ...payoffs.expressions import Constant, WeightedMean, evaluate_expression
from ...specifications.identifiers import _text
from ...spot.pricing import (
    PriceAdjustment,
    PriceFixing,
    PriceStatus,
    SpotPricingResult,
    SpotPricingTerms,
    component_price,
    formula_price,
    resolve_spot_price,
)
from ...spot.pricing import get_fixings as direct_fixings
from ..exceptions import ForwardValidationError
from .currency import comparable_price
from .price_elections import elected_weights

__all__ = ["PriceAdjustment", "PriceFixing", "PriceStatus", "bounded_price", "component_price", "formula_price",
           "get_fixings", "resolve_forward_price"]


def bind_sources(terms, sources, **policy):
    # Store portable Base term records, never provider callables or observed values.
    encoded = {}
    for name, source in sources.items():
        if _text(name, "source") != name or not source.quotation_unit or not source.currency:
            raise ForwardValidationError("Invalid forward price source")
        encoded[name] = json.dumps(source.to_dict(), sort_keys=True, allow_nan=False)
    return replace(terms, parameters={**terms.parameters, "forward_sources": encoded, **policy})


def sources_for(terms):
    return {key: SpotPricingTerms.from_dict(json.loads(value))
            for key, value in terms.parameters.get("forward_sources", {}).items()}


def fixing_sources(terms, prefix=""):
    for fixing in direct_fixings(terms):
        yield replace(fixing, name=prefix + fixing.name), terms
    for name, source in sources_for(terms).items():
        yield from fixing_sources(source, f"{prefix}{name}:")


def get_fixings(terms):
    return tuple(f for f, _ in fixing_sources(terms))


def resolve_forward_price(terms, *, elections=(), basis_fixings=None, **inputs):
    """Resolve a single quotation. The contract applies physical or financial direction."""
    sources = sources_for(terms)
    policy = terms.parameters.get("forward_election")
    if elections and not policy:
        raise ForwardValidationError("No contractual price election")
    if not sources or inputs.get("provisional"):
        return resolve_spot_price(terms, **inputs)
    context = inputs.get("context")
    snapshot = inputs.get("snapshot") or (context.observation_snapshot if context else None)
    cutoffs = [view.as_of for view in (snapshot, context.observation_context if context else None)
               if view and view.as_of]
    if context and context.as_of:
        cutoffs.append(context.as_of.value)
    if inputs.get("as_of") is not None:
        cutoffs.append(UTCTimestamp(inputs["as_of"]).value)
    cutoff = min(cutoffs, default=None)
    selected, missing = sources, ()
    if policy:
        selected, missing = elected_weights(policy, sources, elections, cutoff, inputs.get("payable_quantity"))
    pending = list(missing)
    evidence = []
    params = dict(inputs.get("parameters") or {})
    methods = terms.parameters.get("basis_fx", {})
    conversions = terms.parameters.get("basis_conversion", {})
    if inputs.get("observations") is not None:
        inputs["observations"] = tuple(inputs["observations"])
    child_inputs = {k: v for k, v in inputs.items()
                    if k not in ("settlement_currency", "fx_fixing", "payable_quantity", "quantity_unit")}
    values = {}
    for name in selected:
        result = resolve_forward_price(sources[name], basis_fixings=basis_fixings, **child_inputs)
        evidence.extend(result.resolutions)
        if not result.is_resolved:
            pending.extend(f"{name}:{key}" for key in result.outstanding)
            continue
        value = comparable_price(result, terms, methodology=methods.get(name),
                                 fixing=(basis_fixings or {}).get(name), cutoff=cutoff,
                                 conversion=conversions.get(name))
        if value is None:
            pending.append(f"fx:{name}")
        else:
            values[name] = value
    if pending:
        return SpotPricingResult(status=PriceStatus.UNRESOLVED, currency=terms.currency,
                                 quotation_unit=terms.quotation_unit, outstanding=tuple(pending),
                                 resolutions=tuple(evidence))
    if policy:
        params["elected_price"] = evaluate_expression(WeightedMean(
            tuple(Constant(values[name]) for name in selected), tuple(selected.values())))
    else:
        params.update(values)
    result = resolve_spot_price(terms, **{**inputs, "parameters": params})
    return replace(result, resolutions=tuple(evidence) + result.resolutions)


def bounded_price(terms, *, cap=None, floor=None):
    """``terms`` with a contractual cap and/or floor on the final unit price.

    Bounds apply after commercial adjustments. An existing bound may only be
    tightened, never silently loosened.
    """
    if cap is None and floor is None:
        raise ForwardValidationError("Supply a cap, a floor or both")
    cap = None if cap is None else _exact_decimal(cap, "cap")
    floor = None if floor is None else _exact_decimal(floor, "floor")
    if cap is not None and terms.cap_price is not None and cap > terms.cap_price:
        raise ForwardValidationError("A new cap cannot exceed the agreed cap")
    if floor is not None and terms.floor_price is not None and floor < terms.floor_price:
        raise ForwardValidationError("A new floor cannot fall below the agreed floor")
    new_cap = terms.cap_price if cap is None else cap
    new_floor = terms.floor_price if floor is None else floor
    if new_cap is not None and new_floor is not None and new_floor > new_cap:
        raise ForwardValidationError("The floor cannot exceed the cap")
    return replace(terms, cap_price=new_cap, floor_price=new_floor)

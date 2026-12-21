"""Determine contractual spot consideration from eligible supplied data."""

from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...base.terms import PricingTerms
from ...cashflows.money import _exact_decimal
from ...observables.enums import ObservationOrigin, ObservationStatus
from ...observables.quantities.types import QuantityObservation, QuantityStage
from ...observables.resolution import resolve_observation
from ...observables.context import as_of_context
from ...observables.types import ObservableReference, ObservationKey
from ...payoffs.expressions import (
    Add, Constant, ExpressionNode, Maximum, Minimum, ObservableValue,
    deserialise_expression, partially_evaluate_expression,
)
from ...payoffs.primitives.dimensional import DimensionalValue
from ...specifications.quotation.price_units import PriceUnit
from ..base import SpotInstrument
from ..enums import PriceType
from ..exceptions import SpotValidationError
from ..pricing.currency import payable_amount, settlement_amount
from ..pricing.formula import PriceFixing, get_fixings
from ..pricing.optionality import PriceElection
from ..quantities.measured import known_at, record_id
from ..results.pricing_result import PriceStatus, SpotPricingResult
from ..terms import SpotPricingTerms


def _expression(terms, key, formulas):
    unit = terms.quotation_unit
    if terms.price_type == PriceType.FORMULA:
        if "spot_expression" in terms.parameters:
            expr = deserialise_expression(terms.parameters["spot_expression"])
        else:
            expr = formulas.get(terms.formula_reference)
        if expr is not None and not isinstance(expr, ExpressionNode):
            raise SpotValidationError("Formula reference requires a trusted Payoffs expression")
        if expr is None:
            return None, ()
        fixings = get_fixings(terms)
    elif terms.price_type == PriceType.FIXED:
        if terms.fixed_price is None or terms.benchmark_reference or terms.differential is not None:
            raise SpotValidationError("Fixed price requires a single agreed value")
        expr, fixings = Constant(terms.fixed_price, unit), ()
    else:
        benchmark = terms.benchmark_reference
        if not benchmark or key is None or terms.averaging_convention_id:
            return None, ()
        ref = ObservableReference(observable_id=benchmark.benchmark_id, version=benchmark.version,
                                  provider_id=benchmark.provider_id)
        fixings = (PriceFixing(name=benchmark.benchmark_id, reference=ref, key=key),)
        expr = ObservableValue(benchmark.benchmark_id, unit)
        if terms.differential is not None:
            expr = Add(expr, Constant(terms.differential, unit))
    if terms.floor_price is not None:
        expr = Maximum(expr, Constant(terms.floor_price, unit))
    if terms.cap_price is not None:
        expr = Minimum(expr, Constant(terms.cap_price, unit))
    return expr, fixings


def resolve_spot_price(
    source: SpotPricingTerms | SpotInstrument, *, as_of=None, context=None, observations=None,
    snapshot=None, registry=None, observation_key: ObservationKey | None = None,
    payable_quantity=None, quantity_unit=None, settlement_currency=None, fx_fixing=None,
    provisional=False, election: PriceElection | None = None, parameters=None, formulas=None,
) -> SpotPricingResult:
    """Resolve one unit price and, only for an explicit payable quantity, total consideration.

    An election or price determination cannot use information later than the UTC cutoff.
    Provisional consideration is opt-in. An unavailable final price never falls back to it.
    """
    instrument = source if isinstance(source, SpotInstrument) else None
    terms = instrument.pricing_terms if instrument else source
    if not isinstance(terms, PricingTerms) or not terms.quotation_unit or not terms.currency:
        raise SpotValidationError("A contractual quotation unit and currency are required")
    if not isinstance(terms, SpotPricingTerms):
        terms = SpotPricingTerms.from_dict(terms.to_dict())
    quote = PriceUnit(terms.quotation_unit, terms.currency)
    unit, currency = quote.quotation_unit, quote.currency
    config = terms.parameters
    info = dict(currency=currency, quotation_unit=unit, correction_reference=config.get("correction_reference"),
                dispute_reference=config.get("dispute_reference"))

    def unresolved(*names, resolutions=()):
        return SpotPricingResult(status=PriceStatus.UNRESOLVED, outstanding=tuple(names),
                                 resolutions=tuple(resolutions), **info)

    if context is not None:
        if snapshot is not None and context.observation_snapshot is not None:
            raise SpotValidationError("Supply only one observation snapshot")
        snapshot = snapshot or context.observation_snapshot
    if snapshot is not None and observations is not None:
        raise SpotValidationError("Supply observations or a snapshot")
    cutoffs = []
    observation_context = context.observation_context if context else None
    if observation_context and observation_context.as_of is not None:
        cutoffs.append(observation_context.as_of)
    if as_of is not None:
        cutoffs.append(UTCTimestamp(as_of).value)
    if context is not None and context.as_of is not None:
        cutoffs.append(context.as_of.value)
    if snapshot is not None:
        cutoffs.append(snapshot.as_of)
    cutoff = min(cutoffs) if cutoffs else None
    if isinstance(payable_quantity, QuantityObservation):
        evidence = payable_quantity
        if evidence.quantity_stage != QuantityStage.PAYABLE:
            raise SpotValidationError("Apply an explicit payable rule before determining consideration")
        if instrument and evidence.commodity and evidence.commodity != instrument.commodity.commodity_id:
            raise SpotValidationError("Payable record belongs to a different commodity")
        if quantity_unit is not None:
            raise SpotValidationError("The payable record already supplies its unit")
        if (cutoff is None or known_at(evidence) > cutoff or evidence.status == ObservationStatus.WITHDRAWN
                or evidence.origin in (ObservationOrigin.SIMULATED, ObservationOrigin.FORECAST)
                or (not provisional and (evidence.origin == ObservationOrigin.ESTIMATED
                    or evidence.status not in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)))):
            return unresolved("payable_quantity")
        info["payable_record_id"] = record_id(evidence)
        quantity_unit = evidence.unit
        payable_quantity = evidence.value
    if instrument:
        quantity_unit = quantity_unit or instrument.get_quantity_definition().unit
        contractual = instrument.settlement_terms.settlement_currency
        if contractual and settlement_currency and settlement_currency != contractual:
            raise SpotValidationError("Settlement currency conflicts with the instrument")
        settlement_currency = contractual or settlement_currency
        determination = instrument.dates.price_determination_date
        if determination:
            if not provisional and (cutoff is None or cutoff.date() < determination):
                return unresolved("price_determination_date")
            observation_key = observation_key or ObservationKey(observation_date=determination)
    params = dict(parameters or {})
    if "payable_quantity" in params or "choose_first" in params:
        raise SpotValidationError("Use explicit quantity and election arguments")
    quantity = None
    if payable_quantity is not None:
        amount = _exact_decimal(payable_quantity, "payable quantity")
        if amount < 0 or not quantity_unit:
            raise SpotValidationError("Expected an unsigned payable quantity with a unit")
        quantity = DimensionalValue(amount, quantity_unit)
        params["payable_quantity"] = quantity
    resolutions = []
    variables = {}
    if provisional:
        if not terms.provisional_pricing or "provisional_unit_price" not in config:
            raise SpotValidationError("No provisional price was agreed")
        expression, fixings = Constant(config["provisional_unit_price"], unit), ()
    else:
        if "schedule_as_of" in config and (not cutoff or datetime.fromisoformat(config["schedule_as_of"]) > cutoff):
            return unresolved("fixing_schedule")
        expression, fixings = _expression(terms, observation_key, formulas or {})
        if expression is None:
            return unresolved(terms.formula_reference or "benchmark_fixing")
        if "election_window" in config:
            if election is None or not cutoff or election.elected_at > cutoff:
                return unresolved("price_election")
            start, end = map(datetime.fromisoformat, config["election_window"])
            if not start <= election.elected_at < end:
                raise SpotValidationError("Election outside the contractual window")
            variables["choose_first"] = election.choose_first
        elif election is not None:
            raise SpotValidationError("No price election was agreed")

    def evaluate(values):
        return partially_evaluate_expression(expression, parameters=params, observations=values, variables=variables)

    outcome = evaluate({})
    needed = {d.name for d in outcome.unresolved_dependencies if d.kind == "observable"}
    if needed and cutoff is None:
        return unresolved("knowledge_time")
    if needed:
        if observation_context and observation_context.snapshot_id:
            if snapshot is None:
                return unresolved("observation_snapshot")
            if snapshot.snapshot_id != observation_context.snapshot_id:
                raise SpotValidationError("Conflicting observation snapshot")
        resolution_context = as_of_context(cutoff, context=observation_context)
        records = None if observations is None else tuple(observations)
        values = {}
        for fixing in fixings:
            if fixing.name not in needed or (fixing.publication and fixing.publication > cutoff):
                continue
            candidates = records
            if (context and context.observation_provider and records is None
                    and snapshot is None and registry is None):
                supplied = context.observation_provider.get_observation(
                    fixing.reference.observable_id, observation_date=fixing.key.observation_date, as_of=cutoff,
                )
                candidates = () if supplied is None else (supplied,)
            result = resolve_observation(
                fixing.requirement(unit, currency), observations=candidates, snapshot=snapshot, registry=registry,
                context=resolution_context, pinned_revision_id=fixing.pinned_revision,
                provider_id=fixing.reference.provider_id,
                allowed_provider_ids=context.provider_ids if context and context.provider_ids else None,
            )
            resolutions.append(result)
            if result.is_resolved:
                if result.value.value_type not in ("decimal", "integer"):
                    raise SpotValidationError("Price fixing requires a numeric observation")
                values[fixing.name] = DimensionalValue(result.value.value, result.value.unit or unit)
        outcome = evaluate(values)
    if outcome.value is None:
        return unresolved(*(d.name for d in outcome.unresolved_dependencies), resolutions=resolutions)
    if not isinstance(outcome.value, DimensionalValue):
        raise SpotValidationError("A price expression must return a dimensional price")
    price = outcome.value.to_unit(unit)
    cash = converted = None
    outstanding = ()
    if quantity is not None:
        cash = payable_amount(price, quantity, currency)
        target = settlement_currency or currency
        if target == currency or cutoff is not None:
            converted = settlement_amount(cash, target, fx_fixing=fx_fixing, as_of=cutoff)
        if converted is None:
            outstanding = (f"fx:{currency}/{target}",)
    return SpotPricingResult(
        status=PriceStatus.PROVISIONAL if provisional else PriceStatus.FINAL, unit_price=price.value,
        consideration=cash, settlement_amount=converted, resolutions=tuple(resolutions),
        outstanding=outstanding, **info,
    )

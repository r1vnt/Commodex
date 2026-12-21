"""Offline resolution of independent contractual determinations and their dependencies."""

from dataclasses import replace

from pint.errors import PintError

from ...base.exceptions import CommodexError
from ...payoffs.exceptions import PayoffDimensionError
from ...specifications.types import SpecificationContext
from ..base import SpotInstrument
from ..context import SpotContext
from ..contracts import SpotContract
from ..contracts.commodity import references
from ..delivery import compute_delivery_progress
from ..enums import SpotContractType
from ..exceptions import MissingSpotInputError, SpotValidationError, missing_input_error
from ..protocols import SpotInstrumentProtocol
from ..results.diagnostics import SpotRequirement, SpotResolutionStatus as Status
from ..results.resolved_spot import SpotResolutionResult
from ..settlement.physical import bind_settlement
from .delivery import resolve_delivery
from .obligations import resolve_payments
from .quantities import resolve_quantities
from .settlement import reconcile_evidence, validate_snapshot
from .trade_date import SpotDateResolution, resolve_spot_dates


_WAIT = {
    "delivery": Status.AWAITING_DELIVERY,
    "delivered_quantity": Status.AWAITING_DELIVERY,
    "inspection": Status.AWAITING_INSPECTION,
    "acceptance": Status.AWAITING_ACCEPTANCE,
    "accepted_quantity": Status.AWAITING_ACCEPTANCE,
    "registry_transfer": Status.AWAITING_REGISTRY_TRANSFER,
    "measurement": Status.AWAITING_MEASUREMENT,
    "payable_quantity": Status.AWAITING_MEASUREMENT,
    "measured_quantity": Status.AWAITING_MEASUREMENT,
    "metered_quantity": Status.AWAITING_MEASUREMENT,
    "benchmark_fixing": Status.AWAITING_BENCHMARK_FIXING,
}


def _definition(source, contract):
    if isinstance(source, SpotContract):
        if contract and contract != source:
            raise SpotValidationError("Conflicting contracts")
        contract, source = source, source.instrument
    if contract is not None and not isinstance(contract, SpotContract):
        raise TypeError("Expected a spot contract")
    if not isinstance(source, SpotInstrument):
        if not isinstance(source, SpotInstrumentProtocol):
            raise SpotValidationError("Expected a spot instrument or contract")
        if contract is None:
            raise MissingSpotInputError("Supply a matching spot contract for an external instrument")
        target = contract.instrument
        if (source.instrument_id, source.version, source.trade_date, source.get_terms()) != (
                target.instrument_id, target.version, target.trade_date, target.get_terms()):
            raise SpotValidationError("External definition conflicts with supplied contract")
        source = target
    if contract and contract.instrument != source:
        raise SpotValidationError("Contract and instrument differ")
    source.validate()
    return source, contract


def resolve_spot_specification(instrument, context):
    """Validate pins even when only a specification reference has been supplied."""
    ref = instrument.specification
    pinned = context.pinned_versions.get(ref.specification_id)
    if pinned and context.specification_version not in (None, pinned):
        raise SpotValidationError("Conflicting specification pins")
    version = context.specification_version or pinned
    if version and ref.version not in (None, version):
        raise SpotValidationError("Conflicting specification version")
    if context.specification_provider is not None:
        product_id = instrument.product_id or context.product_id
        if product_id is None:
            raise MissingSpotInputError("Product specification lookup requires a product ID")
        resolved = context.specification_provider.get_product(product_id, context=SpecificationContext(
            product_id=product_id, instrument_id=instrument.instrument_id, contract_id=instrument.contract_id,
            commodity_id=instrument.commodity.commodity_id, effective_date=instrument.trade_date,
            as_of=context.as_of.value if context.as_of else None,
        ))
    elif context.specification_resolver is not None:
        resolved = context.specification_resolver.resolve(
            replace(ref, version=version or ref.version), effective_date=instrument.trade_date, as_of=context.as_of)
    else:
        return ref
    if resolved is None:
        return None
    spec = getattr(resolved, "specification", resolved)
    if (spec.specification_id != ref.specification_id or (version or ref.version) not in (None, spec.version)
            or spec.commodity_id != instrument.commodity.commodity_id
            or (instrument.product_id or context.product_id) not in (None, spec.product_id)):
        raise SpotValidationError("Incompatible product specification")
    if hasattr(spec, "is_effective") and not spec.is_effective(
            instrument.trade_date, as_of=context.as_of.value if context.as_of else None):
        raise SpotValidationError("Specification outside its effective or knowledge period")
    return spec


def _resolve(source, context, *, strict, contract=None, conventions=None, date_inputs=None,
             quantity_records=None, measurement_policy=None, payable_rule=None, pricing_inputs=None,
             conditions=None, delivery_options=None, settlement=None, registry_settlement=None,
             payment_events=None, documents=(), supplied_inputs=(), dvp_reference=None,
             provisional=False, provisional_percentage=1, provisional_amount_actually_paid=0,
             reconcile=False):
    if not isinstance(context, SpotContext):
        raise TypeError("Expected SpotContext")
    instrument, contract = _definition(source, contract)
    original, original_contract = instrument, contract
    pending = []

    def wait(stage, name, status=None, *, diagnostic_code=None):
        item = SpotRequirement(stage, name, status or _WAIT.get(name, Status.AWAITING_CONTRACTUAL_INPUT),
                               diagnostic_code=diagnostic_code)
        if item not in pending:
            pending.append(item)

    if resolve_spot_specification(instrument, context) is None:
        wait("validation", "specification")
    dates = instrument.resolve_dates(context, conventions=conventions, **(date_inputs or {}))
    if dates.is_spot is False:
        raise SpotValidationError("Convention excludes spot classification")
    for message in dates.unresolved:
        wait("dates", message)
    instrument = replace(instrument, dates=dates.dates)
    if contract:
        contract = replace(contract, instrument=instrument)
    else:
        wait("contract", "contractual_parties")
    if not dates.dates.delivery_commencement or not dates.dates.delivery_completion:
        wait("dates", "delivery_dates")
    if dates.dates.payment_due_date is None:
        wait("dates", "payment_due_date")

    if settlement or registry_settlement:
        if context.as_of is None:
            wait("settlement", "knowledge_time")
            settlement = registry_settlement = None
        else:
            for snapshot in (settlement, registry_settlement):
                if snapshot is not None:
                    validate_snapshot(snapshot, context.as_of.value)

    cutoff = context.as_of.value if context.as_of else None
    if context.observation_snapshot:
        cutoff = context.observation_snapshot.as_of
    if context.observation_context and context.observation_context.as_of:
        cutoff = min(cutoff, context.observation_context.as_of)
    if quantity_records is None and context.measurement_provider is not None and (
            payable_rule or instrument.quantity_terms.basis != "fixed"):
        if cutoff is None:
            wait("quantity", "knowledge_time")
        else:
            quantity_records = context.measurement_provider.get_measurements(instrument, context=context)
    records = () if quantity_records is None else tuple(quantity_records)
    if records and not cutoff:
        wait("quantity", "knowledge_time")
    delivery_options = dict(delivery_options or {})
    instalment = settlement.delivery.instalment_id if settlement else delivery_options.get("instalment_id")
    quantities = resolve_quantities(instrument, contract, records, cutoff, measurement_policy, payable_rule,
                                    instalment=instalment is not None)
    available = set(references(supplied_inputs, "contractual input"))
    documents = references(documents, "document")
    available.update(documents)
    for result in quantities.measurements:
        if result.selected:
            available.add(f"{result.selected.quantity_stage}_quantity")
            if result.selected.quantity_stage in ("metered", "inspected"):
                available.update(("measurement", "measured_quantity"))
        elif result.disputed:
            wait("quantity", "measurement_conflict", Status.DISPUTED)
    if quantities.payable is not None:
        available.add("payable_quantity")
    else:
        basis = payable_rule.source_stage if payable_rule else quantities.contracted.basis
        name = f"{basis}_quantity" if basis and basis != "fixed" else "payable_quantity"
        wait("quantity", "payable_rule" if name in available else name)
    if settlement and settlement.contract != contract:
        raise SpotValidationError("Supply settlement for this dated instrument")
    if settlement:
        progress = settlement.progress
        if progress.cumulative_delivered - progress.cumulative_rejected >= progress.contracted_quantity:
            available.add("delivery")
        if settlement.progress.cumulative_accepted >= settlement.progress.contracted_quantity:
            available.add("acceptance")
        if settlement.inspections and all(i.inspection.passed for i in settlement.inspections):
            available.add("inspection")
        if any(i.dispute_reference for i in settlement.inspections):
            wait("inspection", "disputed_inspection", Status.DISPUTED)
    if registry_settlement:
        if registry_settlement.spot.contract != contract:
            raise SpotValidationError("Registry evidence belongs to another contract")
        if compute_delivery_progress(registry_settlement.delivery.state).outstanding_quantity == 0:
            available.update(("registry_transfer", "delivery"))

    prefix = f"{instrument.contract_id or instrument.instrument_id}:{instrument.version}"
    if instalment is not None:
        prefix += f":{instalment}"
    inputs = dict(pricing_inputs or {})
    if "payable_quantity" in inputs or "quantity_unit" in inputs:
        raise SpotValidationError("Supply quantity evidence through quantity_records")
    if instrument.payment_terms and instrument.payment_terms.payment_currency:
        currency = instrument.payment_terms.payment_currency
        if inputs.setdefault("settlement_currency", currency) != currency:
            raise SpotValidationError("Conflicting payment currency")
    pricing = delivery = plan = reconciliation = None
    payments = settlement.payments if settlement else ()
    dependencies = instrument.dependencies
    for stage in dependencies.order():
        if stage not in ("delivery", "pricing", "settlement"):
            continue
        # A pricing prerequisite of delivery requires actual performance. For
        # settlement planning the default delivery dependency is the obligation.
        missing = [name for name in getattr(dependencies, stage) if name not in available]
        for name in missing:
            if stage != "settlement" or name not in ("pricing", "delivery"):
                wait(stage, name)
        if stage == "delivery" and not missing and contract:
            try:
                delivery_id = registry_settlement.obligation_id if registry_settlement else f"{prefix}:delivery"
                delivery = resolve_delivery(contract, delivery_id=delivery_id, conditions=conditions,
                                            delivery_options=delivery_options, existing=settlement)
                plan = settlement or bind_settlement(contract, delivery, conditions)
            except MissingSpotInputError as exc:
                wait(stage, str(exc))
        if stage == "pricing" and not missing:
            try:
                pricing = instrument.resolve_price(context=context, payable_quantity=quantities.payable,
                                                   provisional=provisional, **inputs)
            except (CommodexError, PintError, ValueError, ArithmeticError) as exc:
                if strict:
                    raise
                code = "incompatible_quotation_units" if isinstance(exc, PayoffDimensionError) else None
                wait(stage, str(exc), Status.AWAITING_CONTRACTUAL_INPUT
                     if isinstance(exc, MissingSpotInputError) else Status.INVALID, diagnostic_code=code)
                continue
            for name in pricing.outstanding:
                benchmark = name == "benchmark_fixing" or any(
                    item.requirement_id == name for item in instrument.get_required_observations())
                wait(stage, name, Status.AWAITING_BENCHMARK_FIXING if benchmark else None)
            if pricing.dispute_reference:
                wait(stage, pricing.dispute_reference, Status.DISPUTED)
            elif pricing.is_resolved:
                available.add(stage)
                available.update(r.requirement_id for r in pricing.resolutions if r.is_resolved)
                if provisional:
                    wait(stage, "final_price", Status.AWAITING_BENCHMARK_FIXING
                         if instrument.get_required_observations() else Status.AWAITING_CONTRACTUAL_INPUT)
                else:
                    available.add("final_price")
                if contract and not any(i.status == Status.DISPUTED for i in pending):
                    payments = resolve_payments(contract, pricing, payments, prefix=prefix,
                                                payment_id=registry_settlement.payment.obligation_id
                                                if registry_settlement else None,
                                                provisional_percentage=provisional_percentage,
                                                paid=provisional_amount_actually_paid)
    for name in instrument.requirements.inputs:
        if name not in available:
            wait("contract", name)
    for name in instrument.requirements.documents:
        if name not in documents:
            wait("contract", name)
    for obs in instrument.requirements.observations:
        if obs.requirement_id not in available:
            quality = obs.observation_type in ("assay", "quality", "quality_measurement")
            wait("contract", obs.requirement_id,
                 Status.AWAITING_INSPECTION if quality else Status.AWAITING_BENCHMARK_FIXING,
                 diagnostic_code="missing_quality_measurement" if quality else None)
    if plan:
        plan = replace(plan, payments=payments)
    if reconcile or settlement or registry_settlement or payment_events:
        if not plan:
            wait("settlement", "delivery_obligation")
        elif not context.as_of:
            wait("settlement", "knowledge_time")
        else:
            if payment_events is None:
                cash = context.cashflow_context
                if reconcile and payments and cash is not None and cash.payment_provider is not None:
                    payment_events = cash.payment_provider.get_payment_events(
                        instrument_id=instrument.instrument_id, as_of=context.as_of.value,
                    )
                else:
                    payment_events = ()
            reconciliation = reconcile_evidence(plan, context, registry_settlement=registry_settlement,
                payment_events=payment_events, documents=documents, dvp_reference=dvp_reference)
            plan = reconciliation.plan
            if not reconciliation.delivery_complete:
                name = "delivery" if plan.progress.outstanding_quantity else "acceptance"
                if instrument.contract_type == SpotContractType.CERTIFICATE:
                    name = "registry_transfer"
                wait("settlement", name)
            for name in (*reconciliation.payment_blocks, *reconciliation.delivery_blocks):
                wait("settlement", name)
            if not reconciliation.payment_complete:
                wait("settlement", "payment_confirmation")
    return SpotResolutionResult(source_instrument=original, source_contract=original_contract,
                                as_of=context.as_of.value if context.as_of else None,
                                instrument=instrument, date_resolution=dates, quantities=quantities,
                                delivery=plan.delivery if plan else delivery,
                                pricing=pricing, settlement=plan, payments=payments, reconciliation=reconciliation,
                                outstanding_requirements=tuple(pending))


class SpotResolutionEngine:
    """Use resolve for structured reports or resolve_spot(..., strict=True) to propagate errors."""

    def resolve(self, instrument: SpotInstrumentProtocol | SpotContract, context: SpotContext,
                **inputs) -> SpotResolutionResult:
        return resolve_spot(instrument, context, **inputs)


def resolve_spot(instrument, context, *, strict=False, **inputs) -> SpotResolutionResult:
    """Resolve a definition or a SpotContract without initiating any external action.

    Pass contract= for a separate party binding. Supply quantity_records and an
    optional payable_rule for measurement-based contracts. pricing_inputs and
    date_inputs are forwarded to the existing price and date resolvers.
    Pass settlement= with the dated plan's delivery and acceptance history,
    plus payment_events or registry_settlement, to check actual performance.
    With reconcile=True the shared payment provider can supply missing records.
    An explicit collection, including an empty one, takes priority over provider
    retrieval for both payment_events and quantity_records.
    """
    try:
        result = _resolve(instrument, context, strict=strict, **inputs)
    except (CommodexError, PintError, TypeError, ValueError, ArithmeticError, LookupError) as exc:
        if strict:
            raise
        status = Status.AWAITING_CONTRACTUAL_INPUT if isinstance(exc, MissingSpotInputError) else Status.INVALID
        contract = instrument if isinstance(instrument, SpotContract) else inputs.get("contract")
        source = instrument.instrument if isinstance(instrument, SpotContract) else instrument
        return SpotResolutionResult(
            source_instrument=source if isinstance(source, SpotInstrument) else None,
            source_contract=contract if isinstance(contract, SpotContract) and contract.instrument == source else None,
            as_of=context.as_of.value if isinstance(context, SpotContext) and context.as_of else None,
            outstanding_requirements=(SpotRequirement("validation", str(exc), status),),
        )
    if context.missing_data_policy == "error" and result.outstanding_requirements:
        missing = [item for item in result.outstanding_requirements if item.status not in (Status.DISPUTED, Status.INVALID)]
        if missing:
            raise missing_input_error(missing)
    return result

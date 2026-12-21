"""Offline resolution with independent contractual prerequisites."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.cashflows.settlement import SettlementPaymentEvent
from commodex.instruments.observables.entitlements import EntitlementTransferObservation
from commodex.instruments.observables.types import ObservableReference, Observation, ObservationKey, ObservationValue
from commodex.instruments.spot import (
    CommodityReference, LocationReference, PartyReference, PayableQuantityRule, PriceFixing,
    QuantityTerms, SpecificationReference, SpotContext, SpotContract, SpotConventions, SpotDates,
    SpotDeliveryTerms, SpotDependencies, SpotInstrument, SpotResolutionEngine, SpotResolver,
    SpotSettlementTerms, SpotValidationError, resolve_spot,
)
from commodex.instruments.spot.contracts import (
    BilateralTerms, CertificateTransfer, DeliveryInstalment, DeliveryQuantityLimits, PhysicalTerms,
    fixed_price, provisional_price,
)
from commodex.instruments.spot.references import GradeReference
from commodex.instruments.spot.delivery import AcceptanceDecision, InspectionEvidence, InspectionRecord
from commodex.instruments.spot.environmental import EnvironmentalTerms, RenewableCertificateSpot
from commodex.instruments.spot.pricing import indexed_price
from commodex.instruments.spot.quantities import record_quantity

NOW = datetime(2027, 1, 10, tzinfo=UTC)
DAY = NOW.date()
CTX = SpotContext(as_of=NOW)
QUOTE = dict(currency="USD", quotation_unit="USD/bbl")
FIX = PriceFixing(name="index", reference=ObservableReference(observable_id="OIL"),
                  key=ObservationKey(observation_date=DAY))


@pytest.fixture
def contract():
    return SpotContract(
        parties=BilateralTerms(buyer=PartyReference(party_id="B"), seller=PartyReference(party_id="S")),
        instrument=SpotInstrument(
            instrument_id="EX", contract_id="C", trade_date=DAY, contract_type="physical",
            specification=SpecificationReference(specification_id="S", version="1"),
            commodity=CommodityReference(commodity_id="OIL"),
            dates=SpotDates(trade_date=DAY, payment_due_date=DAY + timedelta(days=5)),
            conventions=SpotConventions(delivery_timing="next_day"),
            pricing_terms=fixed_price(75, **QUOTE), quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="fixed"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism="truck", location_reference=LocationReference(location_id="P")),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
            payment_method="delivery",
        ),
    )


def test_full_and_independent(contract):
    engine = SpotResolutionEngine()
    assert isinstance(engine, SpotResolver)
    result = engine.resolve(contract.instrument, CTX, contract=contract, strict=True)
    assert result.is_resolved, result.outstanding_requirements
    assert result.delivery.state.first_delivery_date == DAY + timedelta(days=1)
    assert result.obligations[1].due_amount == 7500
    assert result.cashflows[0].payment_date == DAY + timedelta(days=5)
    assert contract.instrument.dates.delivery_commencement is None
    standalone = resolve_spot(contract.instrument, CTX)
    assert standalone.pricing.settlement_amount.amount == 7500
    assert standalone.status == "awaiting_contractual_input"


def test_shared_provider_context(contract):
    from commodex.core.calendar.business_days import BusinessDayCalendar
    from commodex.instruments.cashflows.context import CashFlowContext
    from commodex.instruments.observables.types import ObservationContext
    from commodex.instruments.spot import CalendarReference, MissingSpotInputError

    class Calendars:
        def get_calendar(self, calendar_id):
            assert calendar_id == "HUB"
            return BusinessDayCalendar(holidays=(DAY + timedelta(days=1),))

    obs = ObservationContext(as_of=NOW - timedelta(hours=1))
    cash = CashFlowContext(as_of=NOW, observation_context=obs, calendar_provider=Calendars(),
                           specification_version="1", missing_data_policy="error")
    ctx = SpotContext(cashflow_context=cash)
    assert ctx.observation_context is obs and ctx.calendar_provider is cash.calendar_provider
    assert ctx.as_of.value == NOW and ctx.specification_version == "1"
    terms = SpotConventions(prompt_days=1, calendar_reference=CalendarReference(calendar_id="HUB"))
    assert terms.delivery_date(DAY, ctx) == DAY + timedelta(days=2)
    with pytest.raises(MissingSpotInputError, match="contractual_parties"):
        contract.instrument.resolve(ctx)
    for changes in (dict(as_of=obs.as_of), dict(observation_context=ObservationContext()),
                    dict(missing_data_policy="defer"), dict(calendar_provider=Calendars()),
                    dict(specification_version="2")):
        with pytest.raises(SpotValidationError):
            SpotContext(cashflow_context=cash, **changes)
    with pytest.raises(SpotValidationError):
        SpotContext(as_of=NOW, observation_context=ObservationContext(as_of=NOW + timedelta(seconds=1)))


def test_specification_provider_version_and_scope(contract):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from commodex.instruments.specifications.protocols import ProductSpecificationProvider

    provider = Mock(spec=ProductSpecificationProvider)
    provider.get_product.return_value = SimpleNamespace(
        specification_id="S", product_id="P", commodity_id="OIL", version="1",
    )
    ctx = SpotContext(as_of=NOW, specification_provider=provider)
    source = replace(contract, instrument=replace(contract.instrument, product_id="P"))
    assert source.resolve(ctx, strict=True).is_resolved
    request = provider.get_product.call_args.kwargs["context"]
    assert (request.product_id, request.effective_date, request.as_of) == ("P", DAY, NOW)
    provider.get_product.return_value.version = "2"
    with pytest.raises(SpotValidationError):
        source.resolve(ctx, strict=True)


def test_external_conventions_and_measurements(contract):
    from commodex.instruments.spot import DeliveryRule, SpotConvention

    calls = []

    class Provider:
        def get_conventions(self, instrument, *, context):
            assert context.instrument_id == instrument.instrument_id
            calls.append("conventions")
            return (SpotConvention(convention_id="HUB", delivery_rule=DeliveryRule(timing="next_day")),)

        def get_measurements(self, instrument, *, context):
            calls.append("measurement")
            return (record_quantity(90, "bbl", stage="metered", record_id="M", source="A", observed_at=NOW,
                                    method="tank_gauging", basis="gross", commodity="OIL"),)

    source = replace(contract, instrument=replace(contract.instrument, conventions=SpotConventions(),
                     quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="measured")))
    ctx = SpotContext(as_of=NOW, convention_provider=Provider(), measurement_provider=Provider())
    rule = PayableQuantityRule(source_stage="metered", rule_reference="M", unit="bbl")
    result = source.resolve(ctx, payable_rule=rule, strict=True)
    assert result.cashflows[0].amount.value == 6750
    assert calls == ["conventions", "measurement"]
    assert not source.resolve(ctx, payable_rule=rule, quantity_records=()).cashflows
    assert calls.count("measurement") == 1
    early = replace(ctx, as_of=NOW - timedelta(minutes=1))
    assert not source.resolve(early, payable_rule=rule, strict=True).cashflows
    with pytest.raises(SpotValidationError):
        SpotContext(inspection_provider=Provider())


def test_measurement_and_index(contract):
    instrument = replace(contract.instrument, pricing_terms=indexed_price(FIX, differential=1, **QUOTE),
                         quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="measured"))
    contract = replace(contract, instrument=instrument)
    rule = PayableQuantityRule(source_stage="metered", rule_reference="M", unit="bbl")
    first = resolve_spot(contract, CTX, payable_rule=rule, strict=True)
    assert first.delivery and first.dates.delivery_completion
    assert set(first.statuses) == {"awaiting_measurement", "awaiting_benchmark_fixing"}
    assert not first.cashflows
    measurement = record_quantity(95, "bbl", stage="metered", record_id="M", source="A", observed_at=NOW,
                                  method="tank_gauging", basis="gross", commodity="OIL")
    obs = Observation(observation_id="P", observable_reference=FIX.reference, observation_key=FIX.key,
                      value=ObservationValue(value_type="decimal", value=Decimal(74), currency="USD", unit="USD/bbl"),
                      status="final", published_at=NOW)
    inputs = dict(pricing_inputs={"observations": (obs,)}, payable_rule=rule, strict=True)
    price_only = resolve_spot(contract, CTX, **inputs)
    assert price_only.pricing.unit_price == 75 and not price_only.cashflows
    full = resolve_spot(contract, CTX, quantity_records=(measurement,), **inputs)
    assert full.is_resolved and full.cashflows[0].amount.value == 7125
    future = replace(measurement, observed_at=NOW + timedelta(hours=1))
    assert not resolve_spot(contract, CTX, quantity_records=(future,), **inputs).cashflows
    conflict = record_quantity(96, "bbl", stage="metered", record_id="M2", source="B", observed_at=NOW,
                               method="tank_gauging", basis="gross", commodity="OIL")
    disputed = resolve_spot(contract, CTX, quantity_records=(measurement, conflict), **inputs)
    assert disputed.status == "disputed" and not disputed.cashflows
    assert "disputed_delivery_quantity" in {d.code for d in disputed.diagnostics}
    assert type(disputed).from_json(disputed.to_json()) == disputed


def test_inspectable_partial_snapshot(contract):
    from dataclasses import FrozenInstanceError
    from commodex.instruments.spot import ResolvedSpotInstrument, SpotResolutionResult

    original = replace(contract.instrument, pricing_terms=indexed_price(FIX, **QUOTE),
                       dates=SpotDates(trade_date=DAY))
    source = replace(contract, instrument=original)
    result = source.resolve(CTX)
    assert isinstance(result, (ResolvedSpotInstrument, SpotResolutionResult))
    assert result.source_instrument is original and result.source_contract is source
    assert (result.instrument_id, result.source_version, result.as_of) == ("EX", original.version, NOW)
    assert original.dates.delivery_commencement is None
    assert result.delivery_result.dates.delivery_commencement == DAY + timedelta(days=1)
    assert result.quantity_result.payable == 100
    assert result.pricing_result.unit_price is None
    assert result.unresolved_requirements and not result.cashflow_collection
    assert {"missing_benchmark_fixing", "unresolved_payment_date"} <= {d.code for d in result.diagnostics}
    with pytest.raises(FrozenInstanceError):
        result.as_of = NOW
    restored = ResolvedSpotInstrument.from_dict(result.to_dict())
    assert restored == result and restored.lifecycle == result.lifecycle
    assert restored.to_json() == result.to_json()
    assert ResolvedSpotInstrument.from_json(result.to_json()) == result
    with pytest.raises(SpotValidationError):
        replace(result, instrument=replace(result.instrument, version="different"))
    from commodex.core.calendar import serialisation as calendar

    schema, data, diagnostics = calendar.from_dict(result.to_dict())
    assert diagnostics
    with pytest.raises(ValueError, match="Diagnostics"):
        ResolvedSpotInstrument.from_dict(calendar.to_dict((schema, data, ("sequence", ()))))


def test_diagnostics_preserve_independent_stages(contract):
    bad = replace(contract.instrument, pricing_terms=fixed_price(75, currency="USD", quotation_unit="USD/MWh"))
    result = replace(contract, instrument=bad).resolve(CTX)
    assert result.status == "invalid" and result.source_instrument == bad
    assert result.delivery_result.obligation and result.quantity_result.payable == 100
    assert "incompatible_quotation_units" in {d.code for d in result.diagnostics}
    assert not result.cashflows
    foreign = replace(contract.instrument, settlement_terms=replace(contract.instrument.settlement_terms,
                                                                    settlement_currency="EUR"))
    partial = replace(contract, instrument=foreign).resolve(CTX)
    assert "missing_fx_fixing" in {d.code for d in partial.diagnostics}
    assert partial.pricing_result.consideration.amount == 7500
    assert partial.pricing_result.settlement_amount is None


def test_cashflow_and_settlement_roundtrip(contract):
    result = contract.resolve(CTX, reconcile=True)
    restored = type(result).from_json(result.to_json())
    assert restored == result
    assert restored.cashflow_collection.items == result.cashflows
    assert restored.settlement_result.cashflows == restored.cashflow_collection
    assert restored.settlement_result.recorded_events == ()
    assert restored.obligations == result.obligations
    assert restored.payoffs == result.payoffs


def test_prerequisites_and_reconciliation(contract):
    source = replace(contract, instrument=replace(contract.instrument, dependencies=SpotDependencies(pricing=("inspection",))))
    partial = resolve_spot(source, CTX, strict=True)
    assert partial.status == "awaiting_inspection" and partial.delivery and partial.pricing is None
    full = resolve_spot(source, CTX, supplied_inputs=("inspection",), strict=True)
    assert full.is_resolved
    checked = resolve_spot(contract, CTX, reconcile=True, strict=True)
    assert "awaiting_delivery" in checked.statuses
    assert checked.reconciliation and not checked.reconciliation.is_complete


def test_true_up(contract):
    instrument = replace(contract.instrument, pricing_terms=provisional_price(70, final_terms=contract.instrument.pricing_terms))
    source = replace(contract, instrument=instrument)
    initial = resolve_spot(source, CTX, provisional=True, strict=True)
    assert initial.cashflows[0].amount.value == 7000
    final = resolve_spot(source, CTX, settlement=initial.settlement, strict=True)
    assert [flow.amount.value for flow in final.cashflows] == [7000, 500]
    assert [p.amount for p in final.payoffs[1:]] == [7000, 500]
    assert [e.amount for e in final.payment_schedule().entries] == [7000, 500]
    assert len([e for e in final.lifecycle if e.event_type == "payment_due"]) == 2


def test_invalid_scope(contract):
    result = resolve_spot(contract, replace(CTX, instrument_id="OTHER"))
    assert result.status == "invalid" and not result.obligations
    with pytest.raises(SpotValidationError):
        resolve_spot(contract, replace(CTX, specification_version="2"), strict=True)
def test_delivery_dependency_and_late_evidence(contract):
    source = replace(contract, instrument=replace(contract.instrument, dependencies=SpotDependencies(pricing=("delivery",))))
    planned = resolve_spot(source, CTX, strict=True)
    assert planned.status == "awaiting_delivery"
    assert planned.delivery and not planned.pricing
    delivered = planned.settlement.record_delivery(delivery_id="D", quantity=100, source_id="PORT",
                                                    delivered_at=NOW + timedelta(days=1, hours=1))
    before = replace(CTX, as_of=NOW + timedelta(days=1))
    assert resolve_spot(source, before, settlement=delivered).status == "invalid"
    after = replace(CTX, as_of=NOW + timedelta(days=2))
    result = resolve_spot(source, after, settlement=delivered, strict=True)
    assert result.pricing.unit_price == 75
    assert "awaiting_acceptance" in result.statuses
    assert result.cashflows[0].amount.value == 7500


def test_missing_payment_terms_keep_delivery(contract):
    source = replace(contract, instrument=replace(contract.instrument, payment_method=None))
    result = resolve_spot(source, CTX, strict=True)
    assert result.delivery and result.settlement is None
    assert result.cashflows and result.status == "awaiting_contractual_input"


def test_provider_once_and_cutoff(contract):
    calls = []

    class Provider:
        def get_observation(self, reference_id, *, observation_date, as_of):
            calls.append((reference_id, observation_date, as_of))
            return Observation(observation_id="OBS", observable_reference=FIX.reference, observation_key=FIX.key,
                               value=ObservationValue(value_type="decimal", value=Decimal("71.23"),
                                                      currency="USD", unit="USD/bbl"),
                               status="final", published_at=NOW)

    source = replace(contract, instrument=replace(contract.instrument, pricing_terms=indexed_price(FIX, **QUOTE)))
    context = replace(CTX, observation_provider=Provider())
    assert source.required_observables(context)[0].observation_key == FIX.key
    assert not calls
    result = source.resolve(context, strict=True)
    assert result.payoffs[-1].amount == 7123
    assert any(e.event_type == "fixing" for e in result.lifecycle)
    assert result.is_resolved and result.cashflows[0].amount.value == 7123
    assert calls == [("OIL", DAY, NOW)]
    early = resolve_spot(source, replace(context, as_of=NOW - timedelta(minutes=1)), strict=True)
    assert "awaiting_benchmark_fixing" in early.statuses and not early.cashflows
    from commodex.instruments.observables.types import ObservationContext

    cutoff = NOW - timedelta(hours=1)
    nested = replace(context, observation_context=ObservationContext(as_of=cutoff))
    assert not source.resolve(nested, strict=True).cashflows
    assert calls[-1] == ("OIL", DAY, cutoff)


def receipt(flow, timestamp):
    return SettlementPaymentEvent(event_id="E", payment_id="P", kind="payment_confirmed",
        event_timestamp=timestamp, amount=flow.amount.value, currency=flow.currency, payer=flow.payer,
        receiver=flow.receiver, source_system="BANK", target_cashflow_id=flow.cashflow_id)


def test_performance_and_cash_cutoff(contract):
    planned = resolve_spot(contract, CTX, strict=True)
    at = NOW + timedelta(days=1)
    delivered = planned.settlement.record_delivery(delivery_id="D", quantity=100, delivered_at=at, source_id="PORT")
    evidence = InspectionEvidence(inspection=InspectionRecord(inspection_id="I", instrument_id="EX",
        inspector_id="LAB", inspected_at=at, location="P", passed=True, delivery_id="D"))
    accepted = delivered.inspect(evidence, source_id="LAB").decide_acceptance(
        evidence, AcceptanceDecision(outcome="accept", criteria_reference="GRADE", reason="conforming"),
        decided_at=at, party_id="B", source_id="BUYER")
    paid_at = at + timedelta(hours=1)
    inputs = dict(settlement=accepted, payment_events=[receipt(planned.cashflows[0], paid_at)], strict=True)
    pending = resolve_spot(contract, replace(CTX, as_of=at), **inputs)
    assert pending.reconciliation.delivery_complete and not pending.reconciliation.payment_complete
    complete = resolve_spot(contract, replace(CTX, as_of=paid_at), **inputs)
    assert complete.is_resolved and complete.reconciliation.is_complete
    assert not planned.delivery.state.records


def test_cashflow_provider_only_on_explicit_reconciliation(contract):
    from commodex.instruments.cashflows.context import CashFlowContext

    calls = []
    flow, = contract.generate_cashflows(CTX)

    class Payments:
        def get_payment_events(self, *, instrument_id, as_of, **filters):
            calls.append((instrument_id, as_of))
            return (receipt(flow, NOW),)

    context = SpotContext(cashflow_context=CashFlowContext(as_of=NOW, payment_provider=Payments()))
    assert contract.generate_cashflows(context) == (flow,)
    assert not contract.resolve(context, reconcile=True, payment_events=()).reconciliation.payment_complete
    assert not calls
    result = contract.resolve(context, reconcile=True, strict=True)
    assert result.reconciliation.payment_complete and not result.reconciliation.delivery_complete
    assert calls == [("EX", NOW)]


def test_registry_confirmation(contract):
    instrument = replace(contract.instrument, contract_type="certificate",
        commodity=CommodityReference(commodity_id="RENEWABLE"), delivery_terms=SpotDeliveryTerms(),
        quantity_terms=QuantityTerms(quantity=100, unit="REC", basis="fixed"),
        pricing_terms=fixed_price(5, currency="USD", quotation_unit="USD/REC"),
        settlement_terms=SpotSettlementTerms(settlement_method="registry_transfer"))
    source = replace(contract, instrument=instrument, transfer=CertificateTransfer(
        registry_id="R", entitlement_reference="LOT", receiving_account="DEST"))
    pending = resolve_spot(source, CTX, reconcile=True, strict=True)
    assert "awaiting_registry_transfer" in pending.statuses
    assert pending.payoffs[0].entitlement_reference == "LOT"
    assert pending.payoffs[0].registry_reference == "R"
    assert len(pending.obligations) == 2
    dated = pending.settlement.contract
    spot = RenewableCertificateSpot(contract=dated, terms=EnvironmentalTerms(
        programme_id="PROGRAMME", registry_id="R", transfer_eligibility="eligible"))
    registry = spot.settlement(trade=dated.record_trade(trade_id="TR", direction="buy"),
        payment=CashObligation(obligation_id="MONEY", contract_id="C", payer_id="B", receiver_id="S",
            due_date=instrument.dates.payment_due_date, convention_id="TERMS", reference_version="1",
            amount=500, currency="USD"), obligation_id="REG")
    at = NOW + timedelta(days=1)
    confirmation = EntitlementTransferObservation(transfer_id="T", entitlement_reference="LOT",
        registry_reference="R", entitlement_kind="renewable_certificate", unit="REC", source_reference="REGISTRY",
        transferred_at=at, from_account_reference="ORIGIN", to_account_reference="DEST", transferred_quantity=100)
    confirmed = resolve_spot(source, replace(CTX, as_of=at), registry_settlement=registry.confirm(confirmation),
                             payment_events=[receipt(pending.cashflows[0], at)], strict=True)
    assert confirmed.is_resolved and confirmed.delivery.state.entitlement_transferred


def test_generation_shared_payment(contract):
    instrument = contract.instrument
    result = instrument.resolve(CTX, contract=contract)
    physical, monetary = result.payoffs
    flow, = contract.generate_cashflows(CTX)
    delivery, payment = contract.generate_obligations(CTX)
    due, = [e for e in instrument.generate_lifecycle(CTX, contract=contract) if e.event_type == "payment_due"]
    assert physical.component_id == delivery.state.obligation_id
    assert physical.quantity == 100 and physical.unit == "bbl"
    assert monetary.amount == payment.due_amount == 7500
    assert monetary.component_id == due.payload["obligation_id"] == payment.obligation_id == flow.obligation_id
    assert monetary.payment_timing_reference == due.payload["cashflow_id"] == flow.cashflow_id
    entry, = contract.generate_payment_schedule(CTX).entries
    assert entry.entry_id == flow.cashflow_id and entry.dates.adjusted_payment_date == flow.payment_date
    assert result.cashflows == (flow,)
    assert not instrument.generate_cashflows(CTX)
    assert instrument.generate_payoffs(CTX)[0].amount == 7500


def test_generation_payment_rule_and_fixing_window(contract):
    from commodex.instruments.observables.types import ObservationWindow
    from commodex.instruments.spot import DeliveryRule, PaymentRule, SpotConvention

    rule = PaymentRule(trigger="trade_date", convention="deferred")
    convention = SpotConvention(convention_id="RULE", delivery_rule=DeliveryRule(timing="next_day"),
                                payment_rule=rule)
    instrument = replace(contract.instrument, conventions=convention)
    bound = replace(contract, instrument=instrument)
    entry, = bound.generate_payment_schedule(CTX, strict=True).entries
    assert entry.convention_kind == "deferred" and entry.dates.trigger == "trade_date"
    with pytest.raises(SpotValidationError):
        bound.generate_payment_schedule(CTX, convention_kind="in_advance")
    interval = ObservationWindow(start=NOW, end=NOW + timedelta(hours=1))
    fixing = replace(FIX, key=ObservationKey(window=interval), publication=NOW + timedelta(hours=2))
    instrument = replace(instrument, pricing_terms=indexed_price(fixing, **QUOTE))
    events = {e.event_type: e for e in instrument.generate_lifecycle(CTX)}
    assert events["fixing"].window.end_boundary == "exclusive"
    assert events["benchmark_publication"].scheduled_at.value == fixing.publication


def test_generation_negative_and_outstanding(contract):
    from commodex.instruments.spot import SpotRequirements
    from commodex.instruments.base.types import ObservationRequirement

    instrument = replace(contract.instrument, pricing_terms=fixed_price(-3, **QUOTE))
    result = replace(contract, instrument=instrument).resolve(CTX, strict=True)
    assert result.payoffs[-1].amount == -300
    assert result.cashflows[0].payer == contract.parties.seller
    assay = ObservationRequirement(requirement_id="assay", reference_id="LAB", observation_type="assay")
    instrument = replace(instrument, pricing_terms=indexed_price(FIX, **QUOTE),
                         requirements=SpotRequirements(observations=(assay,)),
                         quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="measured"),
                         settlement_terms=replace(instrument.settlement_terms, settlement_currency="EUR"))
    requirements = {r.requirement_id: r for r in instrument.required_observables(CTX)}
    assert set(requirements) == {"index", "measured_quantity", "assay", "fx:USD/EUR"}
    assert requirements["assay"].observable_id == "LAB"
    assert requirements["measured_quantity"].required_unit == "bbl"
    pending = replace(contract, instrument=instrument).resolve(CTX, strict=True)
    assert not pending.cashflows and len(pending.payoffs) == 1
    assert pending.payoffs[0].quantity == 100


def test_generation_warehouse_title(contract):
    from commodex.instruments.spot.contracts import WarehouseReceiptTransfer

    instrument = replace(contract.instrument, contract_type="warehouse_receipt", delivery_terms=SpotDeliveryTerms(),
                         dates=replace(contract.instrument.dates, title_transfer_date=DAY),
                         settlement_terms=SpotSettlementTerms(settlement_method="title_transfer"))
    transfer = WarehouseReceiptTransfer(warehouse=LocationReference(location_id="W"), receipt_id="R", title_reference="D")
    result = replace(contract, instrument=instrument, transfer=transfer).resolve(CTX, strict=True)
    assert result.obligations[0].title_reference == "D"
    assert result.payoffs[0].entitlement_reference == "R"
    assert any(e.payload.get("title_reference") == "D" for e in result.lifecycle)


def test_instalment_never_bills_whole_contract(contract):
    first = DeliveryInstalment(instalment_id="A", quantity=40, delivery_date=DAY + timedelta(days=1),
                               grade=GradeReference(grade_id="G"), location=LocationReference(location_id="P"))
    terms = PhysicalTerms(limits=DeliveryQuantityLimits("bbl", 90, 110),
                          instalments=(first, replace(first, instalment_id="B", quantity=60)))
    source = replace(contract, physical=terms)
    inputs = dict(delivery_options={"instalment_id": "A"}, strict=True)
    pending = resolve_spot(source, CTX, **inputs)
    assert pending.delivery.state.contracted_quantity == 40
    assert pending.pricing.unit_price == 75 and not pending.cashflows
    record = record_quantity(39, "bbl", stage="payable", record_id="A", observed_at=NOW,
                             source="SURVEYOR", method="tank_gauging", basis="gross")
    priced = resolve_spot(source, CTX, quantity_records=[record], **inputs)
    assert priced.cashflows[0].amount.value == 2925


def test_nomination_requires_explicit_payable_rule(contract):
    source = replace(contract, instrument=replace(contract.instrument,
                     quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="nominated")))
    nomination = record_quantity(95, "bbl", stage="nominated", record_id="N", observed_at=NOW,
                                 source="BUYER", method="nomination_schedule", basis="gross")
    pending = resolve_spot(source, CTX, quantity_records=[nomination], strict=True)
    assert pending.quantities.selected("nominated") == nomination and not pending.cashflows
    rule = PayableQuantityRule(source_stage="nominated", rule_reference="AGREED", unit="bbl")
    result = resolve_spot(source, CTX, quantity_records=[nomination], payable_rule=rule, strict=True)
    assert result.cashflows[0].amount.value == 7125

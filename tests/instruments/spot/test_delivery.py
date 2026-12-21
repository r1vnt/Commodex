"""Synthetic Spot fulfilment, external evidence, and contractual remedies."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange
from commodex.instruments.cashflows.charges.fees import ChargeCalculationRule
from commodex.instruments.cashflows.charges.penalties import PenaltySpec
from commodex.instruments.spot import (
    CommodityReference, LocationReference, MissingSpotInputError, PartyReference, QuantityTerms,
    SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument, SpotSettlementTerms,
    SpotValidationError,
)
from commodex.instruments.spot import delivery as d
from commodex.instruments.spot.contracts import BilateralTerms, CertificateTransfer, fixed_price

DAY = date(2027, 1, 8)
BUYER = PartyReference(party_id="BUYER")
SELLER = PartyReference(party_id="SELLER")
POINT = LocationReference(location_id="PORT")
LOCATIONS = d.DeliveryLocations(commercial=POINT, benchmark=LocationReference(location_id="HUB"))
RECORD = dict(delivery_id="D", quantity=100, delivered_at=DAY, source_id="PORT")
DECISION = dict(decided_at=DAY, party_id="BUYER", source_id="LETTER")


@pytest.fixture
def contract():
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id="OIL", contract_id="C", specification=SpecificationReference(specification_id="S"),
            commodity=CommodityReference(commodity_id="OIL"), contract_type="physical", trade_date=DAY,
            quantity_terms=QuantityTerms(quantity=100, unit="bbl", basis="fixed"),
            pricing_terms=fixed_price("75", currency="USD", quotation_unit="USD/bbl"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism="cargo", delivery_start=DAY,
                                             location_reference=POINT, partial_delivery_permitted=True),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery"),
        ),
        parties=BilateralTerms(buyer=BUYER, seller=SELLER),
    )


@pytest.fixture
def plan(contract):
    return d.create_delivery_obligation(contract, obligation_id="O", locations=LOCATIONS, mechanism="cargo_loading")


def test_commercial_terms(contract):
    recipient = PartyReference(party_id="REFINERY")
    terms = d.CommercialDeliveryTerms(
        deliverer=SELLER, recipient=recipient, payer=BUYER, payment_condition="invoice",
        costs=[("loading", SELLER)], insurance_party=BUYER, possession_holder=SELLER,
        incoterm=d.IncotermTerms(
            code="fob", named_place="PORT", version="2020", exceptions=["Clause 9"],
            responsibilities=d.IncotermResponsibilities(
                export_clearance="seller", import_clearance="buyer", main_carriage="buyer",
                carriage_insurance="buyer", unloading_at_destination="buyer", risk_transfer_point="POINT",
            ),
        ),
    )
    args = dict(obligation_id="O", locations=LOCATIONS, mechanism="cargo_discharge")
    with pytest.raises(MissingSpotInputError):
        d.create_delivery_obligation(contract, terms=terms, **args)
    obligation = d.create_delivery_obligation(contract, terms=replace(terms, nomination_reference="N"), **args)
    assert obligation.terms.incoterm.convention.term == "FOB"
    assert obligation.terms.title is None and not obligation.state.risk_transferred
    assert obligation.state.delivery_locations == ("PORT",)
    assert obligation.state.metadata.attributes["recipient"] == "REFINERY"
    with pytest.raises(SpotValidationError):
        d.create_delivery_obligation(contract, **{**args, "mechanism": "rail"})
    with pytest.raises(SpotValidationError):
        d.create_delivery_obligation(contract, **{**args, "locations": d.DeliveryLocations(commercial=LOCATIONS.benchmark)})


@pytest.mark.parametrize("method, kind", [
    ("allocated_bullion", "vault_transfer"), ("unallocated_bullion", "account_transfer"),
    ("book_entry", "book_transfer"), ("warehouse_title_transfer", "warehouse_receipt"),
])
def test_rights_without_shipment(contract, method, kind):
    instrument = replace(contract.instrument, delivery_terms=SpotDeliveryTerms(delivery_mechanism=method))
    plan = d.create_delivery_obligation(replace(contract, instrument=instrument), obligation_id="O",
                                        locations=LOCATIONS, mechanism=method)
    result = plan.record(**RECORD, entitlement_reference="E")
    assert result.state.entitlement_transferred
    assert result.event.payload["entitlement_transfer_kind"] == kind
    with pytest.raises(SpotValidationError):
        replace(plan, state=result.state).record(**RECORD, entitlement_reference="E")


def test_registry(contract):
    instrument = replace(contract.instrument, contract_type="certificate", delivery_terms=SpotDeliveryTerms(),
                         settlement_terms=SpotSettlementTerms(settlement_method="registry_transfer"))
    transfer = CertificateTransfer(registry_id="PORT", entitlement_reference="CERT", receiving_account="ACCOUNT")
    plan = d.create_delivery_obligation(replace(contract, instrument=instrument, transfer=transfer),
                                        obligation_id="O", locations=LOCATIONS, mechanism="registry")
    result = plan.record(**RECORD)
    assert result.state.entitlement_transferred
    assert result.event.payload["receiving_account"] == "ACCOUNT"
    with pytest.raises(SpotValidationError):
        plan.record(**RECORD, entitlement_reference="OTHER")


def test_independent_transfers(plan):
    terms = replace(plan.terms,
                    risk=d.RiskTransferConvention(trigger="vessel_loading", transfer_point="PORT"),
                    title=d.TitleTransferConvention(trigger="payment", transfer_point="PORT", requires_payment=True))
    plan = replace(plan, terms=terms)
    evidence = dict(transferred_at=DAY, source_id="AGENT", from_party="SELLER", to_party="BUYER")
    risk = plan.record_risk(trigger="vessel_loading", **evidence)
    assert risk.state.risk_transferred and not risk.state.title_transferred
    with pytest.raises(MissingSpotInputError):
        plan.record_title(trigger="payment", **evidence)
    title = replace(plan, state=risk.state).record_title(trigger="payment", payment_reference="P", **evidence)
    assert title.state.title_transferred and title.state.risk_transferred


def test_metered_pipeline(contract):
    period = DateRange(start=DAY, end=DAY + timedelta(days=1))
    instrument = replace(contract.instrument, delivery_terms=SpotDeliveryTerms(delivery_mechanism="pipeline"))
    plan = d.create_delivery_obligation(replace(contract, instrument=instrument), obligation_id="O",
                                        locations=LOCATIONS, mechanism="pipeline", mode="continuous", periods=[period])
    with pytest.raises(SpotValidationError):
        plan.record(**RECORD)
    record = plan.record(**RECORD, period=period).state.records[0]
    assert record.delivery_period == period and record.accepted_quantity is None
    assert record.mechanism == "pipeline_delivery"


def test_nomination_window(plan):
    state = d.nomination_state(plan)
    window = d.NominationWindowSpec(window_id="W", instrument_id="OIL", start_at=DAY, end_at=DAY)
    args = dict(purpose="loading", nominating_party_id="BUYER", nominated_quantity=80,
                source_id="OPERATOR", third_party_reference="AGENT")
    with pytest.raises(ValueError):
        d.record_nomination(state, nomination_id="N", window=window, submitted_at=DAY + timedelta(days=1), **args)
    result = d.record_nomination(state, nomination_id="N", window=window, submitted_at=DAY, **args)
    assert result.state.nominations[0].metadata["third_party_reference"] == "AGENT"
    updated = d.record_nomination(result.state, nomination_id="N2", supersedes="N",
                                  window=replace(window, is_renomination=True), submitted_at=DAY, **args)
    assert updated.state.nominations[-1].supersedes_nomination_id == "N"


@pytest.fixture
def evidence():
    return d.InspectionEvidence(
        inspection=d.InspectionRecord(inspection_id="I", instrument_id="OIL", inspector_id="LAB",
                                      inspected_at=DAY, location="PORT", passed=False, delivery_id="D"),
        sampling_records=["SAMPLE"], quality_certificate="QC", quantity_certificate="WEIGHT",
    )


def test_acceptance(plan, evidence):
    state = plan.record(**RECORD).state
    decision = d.AcceptanceDecision(criteria_reference="GRADE", reason="impurity", outcome="partial_rejection",
                                    rejected_quantity=15, replacement_reference="R", unit_price_deduction="0.20")
    result = d.apply_acceptance(state, evidence, decision, **DECISION)
    assert result.state.records[0].accepted_quantity == 85
    assert result.event.payload["replacement"] == "R"
    assert decision.price_adjustment.amount == Decimal("-0.20")
    assert state.records[0].accepted_quantity is None
    with pytest.raises(SpotValidationError):
        d.apply_acceptance(state, evidence, replace(decision, rejected_quantity=100), **DECISION)


def test_unresolved_and_off_spec(plan, evidence):
    state = plan.record(**RECORD).state
    decision = d.AcceptanceDecision(criteria_reference="GRADE", reason="pending", outcome="accept")
    with pytest.raises(SpotValidationError):
        d.apply_acceptance(state, evidence, decision, **DECISION)
    conditional = replace(decision, outcome="conditional", condition_reference="RETEST")
    assert d.apply_acceptance(state, evidence, conditional, **DECISION).state == state
    disputed = replace(evidence, dispute_reference="DISPUTE")
    disputed_action = d.apply_acceptance(state, disputed, replace(decision, outcome="disputed"), **DECISION)
    assert disputed_action.event.status == "disputed" and disputed_action.state == state
    accepted = d.apply_acceptance(state, evidence, replace(decision, outcome="off_spec"), **DECISION)
    assert accepted.state.records[0].accepted_quantity == 100


def test_failure_needs_applicable_remedy(plan):
    args = dict(failure="short_delivery", event_id="F", occurred_at=DAY, evidence_reference="REPORT")
    fact = d.record_delivery_failure(plan.state, **args)
    assert fact.cashflow is None and fact.payoff is None
    rule = d.DeliveryRemedy(
        rule_id="RULE", failure="short_delivery", obligation_id="O", action="compensation",
        penalty=PenaltySpec(
            cashflow_id="CF", instrument_id="OIL", currency="USD", obligor=SELLER, beneficiary=BUYER,
            payment_date=DAY, kind="delivery_shortfall",
            rule=ChargeCalculationRule(basis="fixed_amount", rate_kind="fixed", fixed_amount=Decimal("50")),
        ),
    )
    for party, expected in ((BUYER, 50), (SELLER, -50)):
        result = d.record_delivery_failure(plan.state, remedy=rule, perspective_party=party, **args)
        assert result.cashflow.cashflow_id == "CF" and result.payoff.amount == expected
        assert result.event.rule_id == "RULE"
    with pytest.raises(SpotValidationError):
        d.record_delivery_failure(plan.state, remedy=replace(rule, failure="late_delivery"), **args)

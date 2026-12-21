"""Synthetic programme and registry observations. No external services."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.lifecycle.enums import LifecycleEventType as Event
from commodex.instruments.observables.entitlements import (
    EntitlementCancellationObservation, EntitlementRetirementObservation, EntitlementSurrenderObservation,
    EntitlementTransferObservation,
)
from commodex.instruments.spot import (
    CommodityReference, MissingSpotInputError, PartyReference, QuantityTerms, SpecificationReference,
    SpotContract, SpotDeliveryTerms, SpotInstrument, SpotSettlementTerms, SpotValidationError,
    environmental as e,
)
from commodex.instruments.spot.contracts import BilateralTerms, CertificateTransfer, fixed_price

NOW = datetime(2027, 1, 3, 12, tzinfo=UTC)
COMMON = dict(entitlement_reference="LOT", registry_reference="REG", entitlement_kind="renewable_certificate",
              unit="REC", source_reference="EXTERNAL")
STEP = e.TransferInstruction(instruction_id="I", source_id="AGENT", occurred_at=NOW, registry_date=NOW.date())


@pytest.fixture
def spot():
    instrument = SpotInstrument(
        instrument_id="EXAMPLE", contract_id="C", specification=SpecificationReference(specification_id="SPEC"),
        commodity=CommodityReference(commodity_id="ATTR"), contract_type="certificate", trade_date=date(2027, 1, 1),
        quantity_terms=QuantityTerms(quantity=100, unit="REC", basis="fixed"),
        pricing_terms=fixed_price(10, currency="USD", quotation_unit="USD/REC"),
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="registry", partial_delivery_permitted=True),
        settlement_terms=SpotSettlementTerms(settlement_method="registry_transfer", settlement_currency="USD"),
    )
    contract = SpotContract(
        instrument=instrument,
        parties=BilateralTerms(buyer=PartyReference(party_id="B"), seller=PartyReference(party_id="S")),
        transfer=CertificateTransfer(registry_id="REG", entitlement_reference="LOT", receiving_account="BUY"),
    )
    return e.RenewableCertificateSpot(
        contract=contract, certificate_kind="rec",
        terms=e.EnvironmentalTerms(programme_id="P", registry_id="REG", registry_timezone="UTC",
                                   vintage=2026, technology="wind",
                                   compliance_scheme="SCH", expiry_date=date(2027, 12, 31), transfer_eligibility="eligible",
                                   issuance_status="issued", serial_ranges=["001-100"], retirement_restrictions=["RULE"]),
    )


@pytest.fixture
def plan(spot):
    payment = CashObligation(obligation_id="PAY", contract_id="C", payer_id="B", receiver_id="S",
                             due_date=date(2027, 2, 1), convention_id="TERMS", reference_version="1",
                             amount=1000, currency="USD")
    return spot.settlement(trade=spot.contract.record_trade(trade_id="TRADE", direction="buy"),
                           payment=payment, obligation_id="DEL")


@pytest.fixture
def confirmation():
    return EntitlementTransferObservation(**COMMON, transfer_id="T", transferred_at=NOW + timedelta(hours=1),
                                          from_account_reference="SELL", to_account_reference="BUY",
                                          serial_number_range="001-100", transferred_quantity=100)


def test_execution_and_transfer(plan, confirmation):
    instructed = plan.instruct(STEP)
    pending = instructed.mark_pending(replace(STEP, occurred_at=NOW + timedelta(minutes=5)))
    assert not pending.delivery.state.records
    assert pending.events[-1].status == "pending"
    confirmed = pending.confirm(confirmation)
    assert [event.event_type for event in confirmed.events] == [
        Event.REGISTRY_TRANSFER_INSTRUCTED, Event.REGISTRY_TRANSFER_PENDING, Event.REGISTRY_TRANSFER_CONFIRMED]
    assert confirmed.delivery.state.entitlement_transferred
    assert confirmed.events[-1].status == "completed"
    assert confirmed.events[-1].payload["outstanding_quantity"] == 0
    assert confirmed.payment is plan.payment and not plan.events
    with pytest.raises(SpotValidationError):
        confirmed.confirm(confirmation)
    with pytest.raises(SpotValidationError):
        instructed.mark_pending(replace(STEP, instruction_id="OTHER"))
    with pytest.raises(SpotValidationError):
        instructed.confirm(replace(confirmation, transferred_at=NOW - timedelta(minutes=1)))


@pytest.mark.parametrize("changes", [
    {"to_account_reference": "OTHER"}, {"unit": "kg"}, {"registry_reference": "OTHER"},
    {"entitlement_kind": "carbon_credit"}, {"serial_number_range": "101-200"}, {"transferred_quantity": 101},
    {"entitlement_reference": "OTHER"}, {"scheme_reference": "OTHER"},
])
def test_mismatch(plan, confirmation, changes):
    with pytest.raises(SpotValidationError):
        plan.confirm(replace(confirmation, **changes))


@pytest.mark.parametrize("changes", [
    {"origin": "simulated"}, {"status": "withdrawn"}, {"source_reference": None}, {"serial_number_range": None},
])
def test_unconfirmed(plan, confirmation, changes):
    with pytest.raises(MissingSpotInputError):
        plan.confirm(replace(confirmation, **changes))


def test_distinct_dispositions(plan):
    for kind, record in (
        (Event.CERTIFICATE_RETIREMENT, EntitlementRetirementObservation(
            **COMMON, retirement_id="R", retired_quantity=10, retired_at=NOW)),
        (Event.CERTIFICATE_CANCELLATION, EntitlementCancellationObservation(
            **COMMON, cancellation_id="C", cancelled_quantity=10, cancelled_at=NOW)),
        (Event.CERTIFICATE_SURRENDER, EntitlementSurrenderObservation(
            **COMMON, surrender_id="S", surrendered_quantity=10, surrendered_at=NOW,
            scheme_reference="SCH", compliance_period="2027")),
    ):
        assert plan.spot.disposition_event(record).event_type == kind
        with pytest.raises(TypeError):
            plan.confirm(record)
    assert not plan.delivery.state.records


def test_terms_and_eligibility(plan):
    terms = plan.spot.terms
    assert terms.serial_ranges == ("001-100",)
    assert terms.eligibility_on(terms.expiry_date) == "eligible"
    assert terms.eligibility_on(date(2028, 1, 1)) == "expired"
    with pytest.raises(MissingSpotInputError):
        plan.instruct(replace(STEP, registry_date=date(2028, 1, 1), occurred_at=datetime(2028, 1, 1, tzinfo=UTC)))
    with pytest.raises(SpotValidationError):
        replace(plan.spot, terms=replace(terms, registry_id="OTHER"))
    with pytest.raises(SpotValidationError):
        replace(terms, serial_numbers=["X", "X"])
    with pytest.raises(SpotValidationError):
        replace(plan, payment=replace(plan.payment, currency="EUR"))


def test_partial_records(plan, confirmation):
    terms = replace(plan.spot.terms, serial_ranges=("001-040", "041-100"))
    plan = replace(plan, spot=replace(plan.spot, terms=terms))
    first = replace(confirmation, transferred_quantity=40, serial_number_range="001-040")
    with pytest.raises(SpotValidationError):
        plan.confirm(replace(first, transferred_quantity=100))
    partial = plan.confirm(first)
    assert partial.events[-1].payload["outstanding_quantity"] == 60
    with pytest.raises(SpotValidationError):
        partial.confirm(replace(first, transfer_id="DUP"))
    final = partial.confirm(replace(confirmation, transferred_quantity=60, transfer_id="T2",
                                    serial_number_range="041-100"))
    assert final.events[-1].payload["outstanding_quantity"] == 0
    assert len(final.delivery.state.records) == 2
    assert len(partial.delivery.state.records) == 1


def test_direct_confirmation_eligibility(plan, confirmation):
    for changes in (dict(transfer_eligibility="unknown"), dict(issuance_status="locked"),
                    dict(expiry_date=date(2027, 1, 2)), dict(registry_timezone=None)):
        terms = replace(plan.spot.terms, **changes)
        with pytest.raises(MissingSpotInputError):
            replace(plan, spot=replace(plan.spot, terms=terms)).confirm(confirmation)


def test_families(spot):
    for cls, params, kind in (
        (e.CarbonAllowanceSpot, dict(compliance_period="2027"), "carbon_allowance"),
        (e.CarbonOffsetSpot, dict(credit_category="removal"), "carbon_credit"),
        (e.RenewableFuelCreditSpot, dict(fuel_category="EXAMPLE"), "custom"),
        (e.BiomethaneCertificateSpot, dict(production_facility_reference="F"), "renewable_certificate"),
        (e.EnvironmentalAttributeSpot, {}, "custom"),
    ):
        item = cls(contract=spot.contract, terms=spot.terms, **params)
        assert item.entitlement_kind == kind

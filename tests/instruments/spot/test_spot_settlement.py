"""Independent synthetic delivery and monetary histories."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.observables.entitlements import EntitlementTransferObservation
from commodex.instruments.spot.environmental import CarbonAllowanceSpot, EnvironmentalTerms
from commodex.instruments.cashflows.settlement import SettlementPaymentEvent
from commodex.instruments.spot import (
    CommodityReference, LocationReference, MissingSpotInputError, PartyReference, QuantityTerms,
    SpecificationReference, SpotContract, SpotDeliveryTerms, SpotInstrument, SpotSettlementTerms,
    SpotValidationError, delivery as d, settlement as s,
)
from commodex.instruments.spot.contracts import (
    BilateralTerms, CertificateTransfer, WarehouseReceiptTransfer, fixed_price, provisional_price,
)

DAY = date(2027, 1, 2)
DUE = DAY + timedelta(days=5)
PORT = LocationReference(location_id="PORT")
BUY = PartyReference(party_id="BUY")
SELL = PartyReference(party_id="SELL")
QUOTE = dict(currency="USD", quotation_unit="USD/bbl")


@pytest.fixture
def contract():
    return SpotContract(
        parties=BilateralTerms(buyer=BUY, seller=SELL),
        instrument=SpotInstrument(
            instrument_id="OIL", contract_id="C", trade_date=DAY, contract_type="physical",
            specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id="OIL"),
            pricing_terms=fixed_price(75, **QUOTE),
            quantity_terms=QuantityTerms(quantity=100000, unit="bbl", basis="fixed"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism="truck", delivery_start=DAY, delivery_end=DAY,
                                             location_reference=PORT, partial_delivery_permitted=True),
            settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        ),
    )


def build(contract, condition="acceptance", **kwargs):
    return s.build_spot_settlement(contract, conditions=s.SettlementConditions(condition=condition),
                                   delivery_id="DEL", payment_id="PAY", cashflow_id="CF", payment_date=DUE, **kwargs)


def payment(amount=7500000, kind="payment_confirmed"):
    return SettlementPaymentEvent(event_id="E", payment_id="P", kind=kind, event_timestamp=datetime(2027, 1, 2, tzinfo=UTC),
                                  amount=amount, currency="USD", payer=BUY, receiver=SELL, source_system="BANK",
                                  target_cashflow_id="CF")


def report(plan, *events, **kwargs):
    return s.reconcile_spot_settlement(plan, events, as_of_date=DUE, **kwargs)


def delivered(plan, quantity=100000):
    return plan.record_delivery(delivery_id="D", quantity=quantity, delivered_at=DAY, source_id="PORT")


def accepted(plan):
    evidence = d.InspectionEvidence(inspection=d.InspectionRecord(
        inspection_id="I", instrument_id="OIL", inspector_id="LAB", inspected_at=DAY,
        location="PORT", passed=True, delivery_id="D"))
    inspected = delivered(plan).inspect(evidence, source_id="LAB")
    decision = d.AcceptanceDecision(outcome="accept", criteria_reference="GRADE", reason="conforming")
    return inspected.decide_acceptance(evidence, decision, decided_at=DAY, party_id="BUY", source_id="BUY")


def test_two_obligations(contract):
    plan = build(contract)
    assert plan.delivery.terms.deliverer == SELL and plan.delivery.terms.recipient == BUY
    assert plan.delivery.state.last_delivery_date == DAY
    assert plan.progress.contracted_quantity == 100000 and plan.progress.quantity_unit == "bbl"
    due = plan.payments[0].obligation
    assert (due.due_amount, due.payer, due.receiver, due.due_date) == (7500000, BUY, SELL, DUE)
    assert report(plan, payment()).payment_complete and not report(plan, payment()).is_complete
    performance = accepted(plan)
    assert report(performance).delivery_complete and not report(performance).is_complete
    assert report(performance, payment()).is_complete
    assert not plan.events


def test_partial_and_failed(contract):
    plan = delivered(build(contract), 40000)
    failed = plan.record_failure(failure="short_delivery", event_id="F", occurred_at=DAY, evidence_reference="NOTICE")
    assert failed.failures[0].event.payload["failure"] == "short_delivery"
    assert failed.progress.outstanding_quantity == 60000
    partial = report(failed, payment(3000000, "partial_payment"))
    assert partial.monetary.obligation_positions["CF"].outstanding_amount == 4500000
    assert not report(failed, payment(kind="payment_failed")).payment_complete
    completed = plan.record_delivery(delivery_id="D2", quantity=60000, delivered_at=DAY, source_id="PORT")
    assert completed.progress.cumulative_delivered == 100000
    assert not report(completed).delivery_complete


def test_conditions(contract):
    assert report(build(contract, "advance")).delivery_blocks
    assert not report(build(contract, "advance"), payment()).delivery_blocks
    assert report(build(contract, "after_delivery")).payment_blocks
    assert not report(delivered(build(contract, "after_delivery"))).payment_blocks
    assert report(delivered(build(contract, "inspection"))).payment_blocks
    assert not report(accepted(build(contract, "inspection"))).payment_blocks
    dvp = accepted(build(contract, "delivery_versus_payment"))
    assert not report(dvp, payment()).is_complete
    assert report(dvp, payment(), dvp_reference="LINKED").is_complete
    terms = s.SettlementConditions(condition="documents", documents=s.CashAgainstDocumentsRule(("BOL",)))
    docs = replace(dvp, conditions=terms)
    assert report(docs).payment_blocks == ("BOL",)
    assert not report(docs, documents=("BOL",)).payment_blocks


def test_invoices(contract):
    plan = build(contract, "invoice")
    req = s.InvoiceRequirement(invoice_id="INV", invoice_date=DAY, cashflow_ids=("CF",))
    issued = s.issue_invoices(plan, [req])
    assert issued.payments[0].obligation.invoice_id == "INV"
    assert not report(issued).payment_blocks
    assert report(plan).payment_blocks
    assert s.reconcile_spot_settlement(issued, as_of_date=DAY - timedelta(days=1)).payment_blocks
    with pytest.raises(SpotValidationError):
        s.issue_invoices(issued, [replace(req, invoice_id="INV2")])


@pytest.mark.parametrize("amount,adjustment", [(100000, 500000), (80000, -1000000)])
def test_provisional(contract, amount, adjustment):
    terms = provisional_price(70, final_terms=contract.instrument.pricing_terms)
    contract = replace(contract, instrument=replace(contract.instrument, pricing_terms=terms))
    first = s.build_provisional_spot_payment(contract, cashflow_id="CF", obligation_id="PAY", payment_date=DAY)
    final, result = s.finalise_spot_payment(first, cashflow_id="ADJ", obligation_id="TRUE", payment_date=DUE,
                                           payable_quantity=amount, provisional_amount_actually_paid=2000000)
    assert result.incremental_adjustment_signed == adjustment
    assert result.unpaid_provisional_balance == 5000000
    assert final.obligation.due_amount == abs(adjustment)
    assert final.obligation.payer == (BUY if adjustment > 0 else SELL)
    plan = s.create_spot_settlement(contract, delivery_id="DEL", payments=(first, final),
                                    conditions=s.SettlementConditions(condition="invoice"))
    issued = s.issue_invoices(plan, [s.InvoiceRequirement(invoice_id="P", invoice_date=DAY, cashflow_ids=("CF",)),
                                    s.InvoiceRequirement(invoice_id="F", invoice_date=DUE, cashflow_ids=("ADJ",))])
    assert len(issued.invoices) == 2
    assert not report(issued).payment_complete
    duplicate, _ = s.finalise_spot_payment(first, cashflow_id="AGAIN", obligation_id="SECOND", payment_date=DUE)
    with pytest.raises(SpotValidationError):
        plan.with_payment(duplicate)


def test_negative_price_and_missing_fx(contract):
    negative = replace(contract.instrument, pricing_terms=fixed_price(-2, **QUOTE))
    assert build(replace(contract, instrument=negative)).payments[0].obligation.payer == SELL
    with pytest.raises(MissingSpotInputError):
        build(replace(contract, instrument=replace(negative, settlement_terms=replace(
            negative.settlement_terms, settlement_currency="EUR"))))


def test_warehouse_title(contract):
    instrument = replace(contract.instrument, contract_type="warehouse_receipt", delivery_terms=SpotDeliveryTerms(),
                         settlement_terms=SpotSettlementTerms(settlement_method="warehouse_transfer"))
    contract = replace(contract, instrument=instrument, transfer=WarehouseReceiptTransfer(
        warehouse=PORT, receipt_id="RECEIPT", title_reference="TITLE"))
    terms = d.CommercialDeliveryTerms(deliverer=SELL, recipient=BUY,
        title=d.TitleTransferConvention(trigger="warrant_transfer", transfer_point="PORT"))
    plan = delivered(build(contract, terms=terms))
    assert not report(plan, payment()).delivery_complete
    evidence = dict(trigger="warrant_transfer", transferred_at=DAY, source_id="AGENT")
    with pytest.raises(SpotValidationError):
        s.record_warehouse_title(plan, title_reference="OTHER", **evidence)
    titled = s.record_warehouse_title(plan, title_reference="TITLE", **evidence)
    assert report(titled, payment()).is_complete


def test_registry_evidence(contract):
    instrument = replace(contract.instrument, contract_type="certificate", delivery_terms=SpotDeliveryTerms(),
                         commodity=CommodityReference(commodity_id="ALLOWANCE"),
                         quantity_terms=QuantityTerms(quantity=100, unit="EUA", basis="fixed"),
                         pricing_terms=fixed_price(10, currency="USD", quotation_unit="USD/EUA"),
                         settlement_terms=SpotSettlementTerms(settlement_method="registry_transfer"))
    contract = replace(contract, instrument=instrument, transfer=CertificateTransfer(
        registry_id="REG", entitlement_reference="LOT", receiving_account="BUY-ACCOUNT"))
    plan = build(contract)
    spot = CarbonAllowanceSpot(contract=contract, terms=EnvironmentalTerms(
        programme_id="TEST", registry_id="REG", transfer_eligibility="eligible"))
    registry = spot.settlement(trade=contract.record_trade(trade_id="TRADE", direction="buy"),
        payment=CashObligation(obligation_id="PAY", contract_id="C", payer_id="BUY", receiver_id="SELL",
            due_date=DUE, convention_id="TERMS", reference_version="1", amount=1000, currency="USD"),
        obligation_id="DEL")
    with pytest.raises(SpotValidationError):
        delivered(plan, 100)
    record = EntitlementTransferObservation(transfer_id="X", entitlement_reference="LOT",
        registry_reference="REG", entitlement_kind="carbon_allowance", unit="EUA", source_reference="REG",
        transferred_at=datetime(2027, 1, 2, tzinfo=UTC), from_account_reference="SELL-ACCOUNT",
        to_account_reference="BUY-ACCOUNT", transferred_quantity=100)
    linked = s.link_registry_settlement(plan, registry.confirm(record))
    assert not report(linked).payment_complete
    assert report(linked, payment(1000)).is_complete


def test_missing_amount_and_future_payment(contract):
    plan = s.create_spot_settlement(contract, delivery_id="DEL",
                                    conditions=s.SettlementConditions(condition="acceptance"))
    assert not report(accepted(plan)).is_complete
    future = replace(payment(), event_timestamp=datetime(2028, 1, 1, tzinfo=UTC))
    assert not report(accepted(build(contract)), future).is_complete
    measured = replace(contract, instrument=replace(contract.instrument,
        quantity_terms=QuantityTerms(quantity=100000, unit="bbl", basis="measured")))
    with pytest.raises(MissingSpotInputError):
        build(measured)
    assert build(measured, pricing_inputs={"payable_quantity": 90000}).payments[0].obligation.due_amount == 6750000


def test_negative_provisional_and_reversal(contract):
    terms = provisional_price(-5, final_terms=fixed_price(2, **QUOTE))
    contract = replace(contract, instrument=replace(contract.instrument, pricing_terms=terms))
    prior = s.build_provisional_spot_payment(contract, cashflow_id="CF", obligation_id="PAY", payment_date=DAY)
    adjustment, _ = s.finalise_spot_payment(prior, cashflow_id="ADJ", obligation_id="UP", payment_date=DUE)
    assert prior.obligation.payer == SELL
    assert adjustment.obligation.payer == BUY
    assert adjustment.obligation.due_amount == 700000


def test_no_cash_only_purchase(contract):
    instrument = replace(contract.instrument, settlement_terms=SpotSettlementTerms(settlement_method="cash"))
    with pytest.raises(SpotValidationError):
        build(replace(contract, instrument=instrument))

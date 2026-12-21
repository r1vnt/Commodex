"""Validation, offline history and deterministic batch behaviour."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.spot import (
    InvalidPricingTermsError, InvalidSpotContractError, InvalidTransferReferenceError,
    LocationReference, PartyReference, QuantityTerms, SpotContext, SpotContract, SpotContractHistory,
    SpotDeliveryTerms, SpotFactory, SpotMetadata, SpotRequest, SpotSerialisationError,
    SpotSettlementTerms, SpotValidationError, UnsupportedSpotCommodityError,
    fingerprint_calculation, fingerprint_spot, normalise_spot, resolve_spots, validate_spot,
)
from commodex.instruments.spot.contracts import BilateralTerms, CertificateTransfer, fixed_price
from commodex.instruments.spot.environmental import EnvironmentalTerms
from commodex.instruments.spot.serialisation import from_dict, from_json, migrate_payload, to_dict, to_json

NOW = datetime(2027, 1, 10, tzinfo=UTC)
DAY = NOW.date()
CTX = SpotContext(as_of=NOW)


@pytest.fixture
def contract():
    from commodex.instruments.spot import SpotConventions, SpotDates

    instrument = SpotFactory.crude_oil(
        instrument_id="OIL", contract_id="C", specification="S", trade_date=DAY,
        quantity=QuantityTerms(quantity=100, unit="bbl", basis="fixed"),
        pricing=fixed_price(-2, currency="USD", quotation_unit="USD/bbl"),
        delivery=SpotDeliveryTerms(delivery_mechanism="truck", location_reference=LocationReference(location_id="P")),
        settlement=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency="USD"),
        conventions=SpotConventions(delivery_timing="next_day"), payment_method="delivery",
        dates=SpotDates(trade_date=DAY, payment_due_date=DAY + timedelta(days=4)),
        metadata=SpotMetadata(source_id="SYNTH", external_references={"source": "reference-1"}),
    )
    return SpotContract(instrument=instrument, parties=BilateralTerms(
        buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")))


def test_validation_and_normalisation(contract):
    assert validate_spot(contract, CTX, strict=True).is_valid
    normal = normalise_spot(contract.instrument)
    assert normalise_spot(normal) == normal
    assert normal.resolve(CTX).pricing.consideration.amount == -200
    assert contract.instrument.quantity_terms.unit == "bbl"
    wrong = replace(contract.instrument, pricing_terms=fixed_price(1, currency="USD", quotation_unit="USD/MWh"))
    assert not validate_spot(wrong).is_valid
    with pytest.raises(InvalidPricingTermsError) as exc:
        validate_spot(wrong, strict=True)
    assert exc.value.__cause__ is not None
    product = ProductSpecification(specification_id="S", product_id="P", version="1",
                                   commodity_id="GAS", instrument_type="spot", parameters={"demo": True})
    with pytest.raises(UnsupportedSpotCommodityError):
        validate_spot(contract, specification=product, strict=True)


def test_evidence_separate_from_invalid_terms(contract):
    pending = contract.resolve(CTX, reconcile=True)
    report = validate_spot(pending)
    assert report.is_valid and not report.is_complete and not report.breaches
    failed = pending.settlement.record_failure(failure="non_delivery", event_id="E",
                                               occurred_at=NOW, evidence_reference="NOTICE")
    result = contract.resolve(CTX, settlement=failed, strict=True)
    report = validate_spot(result)
    assert report.breaches[0].reference == "E" and report.is_valid
    assert validate_spot(from_json(to_json(result))) == report
    interrupted = pending.settlement.record_failure(failure="force_majeure_declaration", event_id="F",
                                                    occurred_at=NOW, evidence_reference="NOTICE")
    report = validate_spot(contract.resolve(CTX, settlement=interrupted, strict=True))
    assert report.operational_issues[0].reference == "F" and not report.breaches


def test_tolerance_evidence_at_cutoff(contract):
    from decimal import Decimal
    from commodex.instruments.spot.quantities import QuantityToleranceRule, SpotTolerance, record_quantity

    rule = QuantityToleranceRule.symmetric_percentage(Decimal(".05"), option_holder="buyer")
    fields = dict(source="S", observed_at=NOW, method="tank_gauging", basis="gross")
    nominal = record_quantity(100, "bbl", stage="contracted", record_id="C", **fields)
    later = NOW + timedelta(hours=1)
    measured = record_quantity(94, "bbl", stage="delivered", record_id="D", published_at=later, **fields)
    inputs = dict(contracted=nominal, actual=measured, tolerance=SpotTolerance(rule=rule))
    pending = validate_spot(contract, CTX, **inputs)
    assert pending.missing_inputs and not pending.breaches
    available = SpotContext(as_of=later)
    assert validate_spot(contract, available, **inputs).breaches
    inputs["tolerance"] = SpotTolerance(rule=rule, operational=True)
    report = validate_spot(contract, available, **inputs)
    assert report.operational_issues and not report.breaches


def test_certificate_restriction(contract):
    instrument = replace(contract.instrument, contract_type="certificate",
                         delivery_terms=SpotDeliveryTerms(delivery_mechanism="registry"),
                         settlement_terms=SpotSettlementTerms(settlement_method="registry_transfer"))
    source = replace(contract, instrument=instrument, transfer=CertificateTransfer(
        registry_id="R", entitlement_reference="L", receiving_account="A"))
    terms = EnvironmentalTerms(programme_id="P", registry_id="R", transfer_eligibility="eligible",
                               expiry_date=DAY)
    assert validate_spot(source, environmental_terms=terms, registry_date=DAY).is_valid
    with pytest.raises(InvalidTransferReferenceError):
        validate_spot(source, environmental_terms=terms, registry_date=DAY + timedelta(days=1), strict=True)


def test_retroactive_history_and_executions(contract):
    history = SpotContractHistory(original=contract, recorded_at=NOW)
    known = NOW + timedelta(days=10)
    changed = replace(contract.instrument, pricing_terms=fixed_price(3, currency="USD", quotation_unit="USD/bbl"))
    amended = history.amend(new_version="2", effective_date=DAY, recorded_at=known, reason="correction",
                            instrument=changed)
    assert not history.amendments
    assert amended.resolve(DAY, as_of=known - timedelta(seconds=1)) == contract
    assert amended.resolve(DAY, as_of=known).instrument == changed
    assert from_json(to_json(amended)) == amended
    trade = contract.record_trade(trade_id="T1", direction="sell")
    second = contract.record_trade(trade_id="T2", direction="sell")
    assert fingerprint_spot(trade) != fingerprint_spot(second)
    with pytest.raises(InvalidSpotContractError):
        SpotContractHistory(original=trade, recorded_at=NOW)
    with pytest.raises(SpotValidationError):
        amended.amend(new_version="1", effective_date=DAY, recorded_at=known, reason="reuse")


def test_interchange_and_fingerprints(contract):
    from commodex.core.calendar import serialisation as calendar

    for source in (contract, contract.instrument, contract.instrument.get_terms(), contract.instrument.pricing_terms,
                   contract.record_trade(trade_id="T", direction="buy")):
        assert from_json(to_json(source)) == source
        assert from_dict(to_dict(source)) == source
    result = contract.resolve(CTX)
    _, data, issues = calendar.from_dict(to_dict(result))
    old = calendar.to_dict(("spot.result/1", data, issues))
    assert from_dict(migrate_payload(old)) == result
    with pytest.raises(SpotSerialisationError):
        from_dict(calendar.to_dict(("future", data, issues)))
    assert fingerprint_spot(from_json(to_json(contract))) == fingerprint_spot(contract)
    assert fingerprint_calculation(result) == fingerprint_calculation(from_dict(old))
    assert fingerprint_calculation(result) != fingerprint_calculation(contract.resolve(replace(CTX, as_of=NOW + timedelta(days=1))))


def test_batch_order_and_failure(contract):
    requests = (contract, SpotRequest(None, {"strict": True}), contract.instrument)
    single = resolve_spots(requests, CTX)
    parallel = resolve_spots(requests, CTX, workers=2, chunk_size=2)
    assert [item.index for item in parallel] == [0, 1, 2]
    assert [item.result for item in parallel] == [item.result for item in single]
    assert parallel[0].result.is_resolved and parallel[1].error.__cause__ is not None
    assert parallel[2].result.unresolved_requirements
    assert resolve_spots([], CTX) == ()
    with pytest.raises(SpotValidationError):
        resolve_spots(requests, CTX, fail_fast=True)

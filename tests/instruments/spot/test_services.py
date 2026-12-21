"""Synthetic prompt service purchases."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from commodex.core.calendar.types import TimeInterval
from commodex.instruments.base.types import InstrumentQuantity, InstrumentReference
from commodex.instruments.cashflows.charges.fees import ChargeCalculationRule
from commodex.instruments.spot import (
    CommodityReference, LocationReference, PartyReference, QuantityTerms, SpecificationReference,
    SpotContract, SpotDeliveryTerms, SpotInstrument, SpotSettlementTerms, SpotValidationError,
)
from commodex.instruments.spot.contracts import BilateralTerms, fixed_price
from commodex.instruments.spot.services import (
    CapacitySpot, FreightSpot, ServiceTerms, StorageSpot, TransportationSpot, TransportMode,
)


@pytest.fixture
def contract():
    return SpotContract(
        instrument=SpotInstrument(
            instrument_id="SERVICE", contract_id="EXAMPLE", specification=SpecificationReference(specification_id="SPEC"),
            commodity=CommodityReference(commodity_id="GAS"), contract_type="service", trade_date=date(2027, 3, 27),
            quantity_terms=QuantityTerms(quantity=100, unit="MWh", basis="fixed"),
            pricing_terms=fixed_price(10, currency="USD", quotation_unit="USD/MWh"),
            delivery_terms=SpotDeliveryTerms(delivery_mechanism="service"),
            settlement_terms=SpotSettlementTerms(settlement_method="cash", settlement_currency="USD"),
        ),
        parties=BilateralTerms(buyer=PartyReference(party_id="BUY"), seller=PartyReference(party_id="SELL")),
    )


@pytest.fixture
def terms():
    zone = ZoneInfo("Europe/London")
    return ServiceTerms(
        period=TimeInterval(datetime(2027, 3, 28, tzinfo=zone), datetime(2027, 3, 29, tzinfo=zone)),
        location=LocationReference(location_id="FACILITY"),
        reserved_capacity=InstrumentQuantity(quantity=10, unit="MW"),
        fee_rules=[
            ChargeCalculationRule(basis="fixed_amount", rate_kind="fixed", fixed_amount=50),
            ChargeCalculationRule(basis="delivered_quantity", rate_kind="per_unit", rate=Decimal(".15"), basis_unit="MWh"),
        ],
        performance_conditions=["AVAILABILITY"], cancellation_rights=["NOTICE"],
    )


def test_storage_and_service_terms(contract, terms):
    profile = StorageSpot(contract=contract, terms=terms, space_reference="TANK",
                          commodity_contract=InstrumentReference(instrument_id="PURCHASE"),
                          service_reference=InstrumentReference(instrument_id="STORE", version="2"))
    assert profile.terms.duration == timedelta(hours=23)
    assert profile.service_quantity.quantity == 100
    assert profile.service_quantity.unit == "MWh"
    assert profile.terms.reserved_capacity.quantity == 10
    assert profile.terms.reserved_capacity.unit == "MW"
    assert profile.terms.fee_rules[0].fixed_amount == 50
    assert profile.terms.fee_rules[1].rate == Decimal(".15")
    assert profile.terms.cancellation_rights == ("NOTICE",)
    assert profile.service_reference.version == "2"
    with pytest.raises(FrozenInstanceError):
        terms.performance_conditions = ()


@pytest.mark.parametrize("mode", ["pipeline", "rail", "road", "terminal"])
def test_transport(contract, terms, mode):
    item = TransportationSpot(contract=contract, terms=terms, mode=mode)
    assert item.mode == (TransportMode.TRUCK if mode == "road" else mode)


def test_freight(contract, terms):
    voyage = FreightSpot(contract=contract, terms=terms, destination=LocationReference(location_id="PORT"),
                         voyage_reference="VOYAGE")
    assert voyage.destination.location_id == "PORT"
    assert voyage.terms.location.location_id == "FACILITY"
    with pytest.raises(SpotValidationError):
        replace(voyage, contract=replace(contract, instrument=replace(contract.instrument, contract_type="physical")))


def test_capacity_right_requires_identity(contract, terms):
    reservation = CapacitySpot(contract=contract, terms=terms, kind="reservation")
    right = replace(reservation, kind="transferable_right", entitlement_reference="R")
    assert right.entitlement_reference == "R"
    with pytest.raises(SpotValidationError):
        replace(reservation, entitlement_reference="R")
    with pytest.raises(SpotValidationError):
        replace(right, entitlement_reference=None)
    with pytest.raises(SpotValidationError):
        replace(reservation, terms=replace(terms, reserved_capacity=None))


def test_invalid_service_terms(terms):
    with pytest.raises(SpotValidationError):
        replace(terms, period=TimeInterval(terms.period.start, terms.period.start))
    with pytest.raises(SpotValidationError):
        replace(terms, reserved_capacity=InstrumentQuantity(quantity=0, unit="MW"))
    with pytest.raises(SpotValidationError):
        replace(terms, fee_rules=(replace(terms.fee_rules[1], basis_unit=None),))

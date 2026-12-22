"""Construct typed spot definitions from the version 1 external record format."""

from datetime import date, datetime
from decimal import Decimal

from ..base import SpotProduct
from ..contracts import BilateralTerms, SpotContract, fixed_price
from ..conventions import SpotConvention, SpotConventions
from ..delivery.dates import SpotDates
from ..delivery.windows import DeliveryRule
from ..exceptions import InvalidSpotContractError
from ..references import CommodityReference, LocationReference, GradeReference, PartyReference, SpecificationReference
from ..terms import QuantityTerms, SpotDeliveryTerms, SpotSettlementTerms
from ..validation import validate_spot
from .broker_records import broker_trade
from .exchange_records import exchange_trade


def product(data):
    return SpotProduct(product_id=data["product_id"], contract_type=data["contract_type"],
                       commodity=CommodityReference(commodity_id=data["commodity_id"]),
                       specification=SpecificationReference(specification_id=data["specification_id"],
                                                            version=data["specification_version"]))


def convention(data, recorded_at):
    return SpotConvention(
        convention_id=data["convention_id"], version=data["version"], recorded_at=recorded_at,
        contract_id=data["contract_id"], effective_from=date.fromisoformat(data["effective_from"]),
        effective_to=date.fromisoformat(data["effective_to"]) if "effective_to" in data else None,
        delivery_rule=DeliveryRule(timing=data["timing"], offset_days=data.get("offset_days")),
    )


def pricing(data):
    return fixed_price(Decimal(data["fixed_price"]), currency=data["currency"], quotation_unit=data["quotation_unit"])


def quantity(data):
    return QuantityTerms(quantity=Decimal(data["quantity"]), unit=data["unit"], basis=data["basis"])


def delivery(data):
    return SpotDeliveryTerms(
        delivery_mechanism=data["delivery_mechanism"],
        location_reference=LocationReference(location_id=data["location_id"]),
        grade_reference=GradeReference(grade_id=data["grade_id"]) if "grade_id" in data else None,
    )


def contract(data, executed_at=None):
    day = date.fromisoformat(data["trade_date"])
    handover = date.fromisoformat(data["delivery_date"])
    if handover < day:
        raise InvalidSpotContractError("Delivery precedes the spot trade date")
    price = pricing(data["pricing_terms"])
    instrument = product(data["product"]).create_instrument(
        instrument_id=data["instrument_id"], contract_id=data["contract_id"], trade_date=day,
        conventions=SpotConventions(delivery_timing="custom"),
        dates=SpotDates(trade_date=day, execution_timestamp=executed_at,
                        delivery_commencement=handover, delivery_completion=handover,
                        payment_due_date=date.fromisoformat(data["payment_due_date"])),
        pricing_terms=price, quantity_terms=quantity(data["quantity_terms"]),
        delivery_terms=delivery(data["delivery_terms"]), payment_method="delivery",
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery", settlement_currency=price.currency),
    )
    result = SpotContract(instrument=instrument, parties=BilateralTerms(
        buyer=PartyReference(party_id=data["buyer"]), seller=PartyReference(party_id=data["seller"])))
    validate_spot(result, strict=True)
    return result


def trade(data):
    source = contract(data["contract"], datetime.fromisoformat(data["executed_at"]))
    if source.instrument.quantity_terms.basis != "fixed":
        raise InvalidSpotContractError("An execution requires an explicit fixed allocation")
    if data["execution_method"] == "exchange":
        return exchange_trade(source, data)
    if data["execution_method"] == "voice_broker":
        return broker_trade(source, data)
    return source.record_trade(trade_id=data["trade_id"], direction=data["direction"])

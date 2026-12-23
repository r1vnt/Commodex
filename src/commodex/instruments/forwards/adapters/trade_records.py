"""Typed forward definitions from the version 1 external record format.

Every function takes the ``data`` part of an already schema-validated record
and returns the shared typed objects, built through the forward factory and
contract builders, so an external record can never create a forward that the
library itself would reject. Decimal values arrive as strings and stay exact.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ....core.conventions.types import EffectivePeriod
from ...base.contract import MasterAgreementReference
from ...cashflows.money import Money
from ...observables.types import ObservableReference, ObservationKey
from ...spot.pricing.formula import PriceFixing
from .. import pricing as p
from ..base import ForwardTrade
from ..context import ElectionDecisions
from ..conventions import ForwardConventions
from ..exceptions import InvalidForwardContractError
from ..exposure.common import ForwardExposure
from ..factory import ForwardFactory
from ..lifecycle.amendments import ForwardAmendment
from ..quantities import QuantityAmount
from ..references import (
    CommodityReference,
    GradeReference,
    LocationReference,
    PartyReference,
    SpecificationReference,
)
from ..structures.multi_leg import StructureLeg
from ..terms import ForwardDeliveryTerms, ForwardFlexibilityTerms, ForwardQuantityTerms

__all__ = [
    "amendment",
    "contract",
    "convention",
    "delivery",
    "election",
    "exposure",
    "exposure_to_data",
    "fixing",
    "flexibility",
    "leg",
    "pricing",
    "quantity",
    "settlement",
    "strip",
    "trade",
]


def _day(value):
    return date.fromisoformat(value) if value is not None else None


def _instant(value):
    return datetime.fromisoformat(value) if value is not None else None


def _dec(value):
    return Decimal(value) if value is not None else None


def fixing(data) -> PriceFixing:
    return PriceFixing(name=data["name"], reference=ObservableReference(observable_id=data["observable_id"]),
                       key=ObservationKey(observation_date=date.fromisoformat(data["observation_date"])))


def quantity(data) -> ForwardQuantityTerms:
    extra = {"basis": data["basis"]} if "basis" in data else {}
    return ForwardQuantityTerms(quantity=Decimal(data["quantity"]), unit=data["unit"], **extra)


def pricing(data):
    """Pricing terms built with the shared pricing builders (section 7)."""
    quote = {"currency": data["currency"], "quotation_unit": data["quotation_unit"]}
    method = data["method"]
    if method == "fixed":
        return p.fixed_price(Decimal(data["price"]), **quote)
    if method == "floating":
        return p.indexed_price(fixing(data["fixing"]), **quote)
    if method == "differential":
        return p.differential_price(fixing(data["fixing"]), Decimal(data["differential"]), **quote)
    if method == "indexed":
        return p.indexed_price(fixing(data["fixing"]), multiplier=Decimal(data.get("multiplier", "1")),
                               differential=Decimal(data.get("differential", "0")), **quote)
    if method == "average":
        fixings = [fixing(f) for f in data["fixings"]]
        weights = None
        if "weights" in data:
            if len(data["weights"]) != len(fixings):
                raise InvalidForwardContractError("Supply one weight per fixing")
            weights = tuple(Decimal(w) for w in data["weights"])  # in fixing order
        return p.average_price(fixings, weights=weights, **quote)
    if method == "basis":
        return p.basis_price(fixing(data["receive"]), fixing(data["pay"]), **quote)
    raise InvalidForwardContractError(f"Unknown pricing method {method!r}")


def delivery(data) -> ForwardDeliveryTerms:
    return ForwardDeliveryTerms(
        delivery_start=_day(data.get("start")), delivery_end=_day(data.get("end")),
        location_reference=LocationReference(location_id=data["location_id"]) if "location_id" in data else None,
        grade_reference=GradeReference(grade_id=data["grade_id"]) if "grade_id" in data else None,
        delivery_mechanism=data.get("mechanism"), incoterm=data.get("incoterm"),
    )


def settlement(data) -> tuple[str, str | None]:
    return data["method"], data.get("currency")


def flexibility(data) -> ForwardFlexibilityTerms:
    return ForwardFlexibilityTerms(mode=data["mode"], rule_reference=data.get("rule_reference"))


def convention(data) -> ForwardConventions:
    agreement = None
    if "agreement_id" in data:
        agreement = MasterAgreementReference(agreement_id=data["agreement_id"],
                                             agreement_type=data.get("agreement_type"))
    return ForwardConventions(
        agreement=agreement, execution=data.get("execution"), clearing=data.get("clearing"),
        effective_period=EffectivePeriod(_day(data.get("effective_from")), _day(data.get("effective_to"))),
    )


def _definition(data) -> dict:
    """The keyword arguments shared by contracts and strips."""
    method, currency = settlement(data["settlement"])
    terms = {
        "trade_date": date.fromisoformat(data["trade_date"]),
        "commodity": CommodityReference(commodity_id=data["commodity_id"]),
        "specification": SpecificationReference(specification_id=data["specification_id"],
                                                version=data.get("specification_version")),
        "quantity": quantity(data["quantity"]), "pricing": pricing(data["pricing"]),
        "settlement": method, "settlement_currency": currency,
    }
    for key in ("effective_date", "maturity_date"):
        if key in data:
            terms[key] = date.fromisoformat(data[key])
    for key in ("contract_id", "product_id"):
        if key in data:
            terms[key] = data[key]
    if "flexibility" in data:
        terms["flexibility_terms"] = flexibility(data["flexibility"])
    if "convention" in data:
        terms["conventions"] = convention(data["convention"])
    return terms


def contract(data):
    """A deliverable contract, or a cash-settled one when a settlement reference is given."""
    terms = _definition(data)
    terms["instrument_id"] = data["instrument_id"]
    if "delivery" in data:
        terms["delivery"] = delivery(data["delivery"])
    if "settlement_reference" in data:
        return ForwardFactory.cash_settled(direction=data["direction"],
                                           reference=fixing(data["settlement_reference"]), **terms)
    return ForwardFactory.deliverable(direction=data["direction"], **terms)


def trade(data) -> ForwardTrade:
    source = contract(data["contract"])
    return ForwardTrade(
        trade_id=data["trade_id"], instrument=source.instrument,
        party=PartyReference(party_id=data["party"]), counterparty=PartyReference(party_id=data["counterparty"]),
        direction=data["contract"]["direction"], quantity=Decimal(data.get("quantity", data["contract"]["quantity"]
                                                                           ["quantity"])),
        execution_method=data["execution_method"], execution_price=_dec(data.get("execution_price")),
        transaction_id=data.get("transaction_id"), executed_at=_instant(data.get("executed_at")),
    )


def leg(data) -> StructureLeg:
    return StructureLeg(leg_id=data["leg_id"], contract=contract(data["contract"]),
                        buyer=PartyReference(party_id=data["buyer"]), seller=PartyReference(party_id=data["seller"]),
                        role=data.get("role", "leg"), credit_reference=data.get("credit_reference"))


def strip(data):
    periods = [(date.fromisoformat(x["start"]), date.fromisoformat(x["end"])) for x in data["periods"]]
    return ForwardFactory.strip(strip_id=data["strip_id"], periods=periods, **_definition(data))


def election(data) -> tuple[str, datetime, ElectionDecisions]:
    """``(instrument_id, decided_at, decisions)``: decisions already made, never chosen by the library."""
    decisions = ElectionDecisions(
        quantity=_dec(data.get("quantity")), delivery_date=_day(data.get("delivery_date")),
        location=LocationReference(location_id=data["location_id"]) if "location_id" in data else None,
        grade=GradeReference(grade_id=data["grade_id"]) if "grade_id" in data else None,
    )
    return data["instrument_id"], datetime.fromisoformat(data["decided_at"]), decisions


def amendment(data) -> ForwardAmendment:
    amended = contract(data["amended_contract"]).instrument
    return ForwardAmendment(
        amendment_id=data["amendment_id"], kind=data["kind"], reason=data["reason"],
        effective_date=date.fromisoformat(data["effective_date"]),
        recorded_at=datetime.fromisoformat(data["recorded_at"]), amended_terms=amended,
        affected_periods=tuple(data.get("affected_periods", ())), affected_legs=tuple(data.get("affected_legs", ())),
        correction=data.get("correction", False),
    )


def exposure(data) -> ForwardExposure:
    q, m = data.get("quantity"), data.get("amount")
    return ForwardExposure(
        instrument_id=data["instrument_id"], leg_id=data.get("leg_id"), exposure_type=data["exposure_type"],
        direction=data["direction"], commodity=CommodityReference(commodity_id=data["commodity_id"]),
        calculation_status=data["calculation_status"], physical=data["physical"],
        quantity=QuantityAmount(Decimal(q["quantity"]), q["unit"]) if q else None,
        amount=Money(amount=Decimal(m["amount"]), currency=m["currency"]) if m else None,
        grade=GradeReference(grade_id=data["grade_id"]) if "grade_id" in data else None,
        delivery_start=_day(data.get("delivery_start")), delivery_end=_day(data.get("delivery_end")),
        delivery_location=LocationReference(location_id=data["location_id"]) if "location_id" in data else None,
        pricing_reference=ObservableReference(observable_id=data["pricing_reference"])
        if "pricing_reference" in data else None,
        fixing_date=_day(data.get("fixing_date")), quotation_currency=data.get("quotation_currency"),
        settlement_currency=data.get("settlement_currency"), notes=tuple(data.get("notes", ())),
    )


def exposure_to_data(item: ForwardExposure) -> dict:
    """The record ``data`` for an exposure, so exposures can be handed to other systems."""
    out = {"instrument_id": item.instrument_id, "exposure_type": str(item.exposure_type),
           "direction": str(item.direction), "commodity_id": item.commodity.commodity_id,
           "calculation_status": str(item.calculation_status), "physical": item.physical}
    if item.leg_id:
        out["leg_id"] = item.leg_id
    if item.quantity is not None:
        out["quantity"] = {"quantity": str(item.quantity.magnitude), "unit": item.quantity.unit}
    if item.amount is not None:
        out["amount"] = {"amount": str(item.amount.amount), "currency": item.amount.currency}
    optional = {"grade_id": item.grade and item.grade.grade_id,
                "location_id": item.delivery_location and item.delivery_location.location_id,
                "pricing_reference": item.pricing_reference and item.pricing_reference.observable_id,
                "delivery_start": item.delivery_start and item.delivery_start.isoformat(),
                "delivery_end": item.delivery_end and item.delivery_end.isoformat(),
                "fixing_date": item.fixing_date and item.fixing_date.isoformat(),
                "quotation_currency": item.quotation_currency, "settlement_currency": item.settlement_currency}
    out.update({k: v for k, v in optional.items() if v})
    if item.notes:
        out["notes"] = list(item.notes)
    return out

"""Section 25: forward curve and pricing integration interfaces."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardTrade,
    ForwardValidationError,
    PartyReference,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import market_data as md
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.references import LocationReference
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

PAY = date(2027, 3, 10)
AS_OF = datetime(2027, 2, 5, tzinfo=UTC)
CTX = ForwardContext(as_of=AS_OF)
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
BUYER, SELLER = PartyReference(party_id="BUYER"), PartyReference(party_id="SELLER")
PARTIES = {"buyer": BUYER, "seller": SELLER, "payment_date": PAY}
HUB = LocationReference(location_id="HUB")


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


def observed(fix, price):
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=D(price), unit="USD/bbl", currency="USD"),
                       published_at=datetime(2027, 2, 1, tzinfo=UTC), status="final")


def instrument(pricing, *, quantity=10000, method="cash", unit="bbl", settlement_currency="USD"):
    return ForwardInstrument(
        instrument_id="F1", commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=date(2027, 1, 4),
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=pricing,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 3, 1), delivery_end=date(2027, 3, 31),
                                            location_reference=HUB),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=settlement_currency),
        maturity_date=date(2027, 3, 31),
    )


JAN, MAR = fixing("IDX-JAN", date(2027, 1, 29)), fixing("IDX-MAR", date(2027, 3, 31))


def cash_forward(reference=MAR, **extra):
    return c.cash_settled(instrument(p.fixed_price(70, **QUOTE), **extra), reference=reference, direction="buy")


class Curve:
    def get_forward_price(self, key, *, curve_id, context):
        assert key.location == HUB and key.quotation_unit == "USD/bbl"
        return D("74.50")


class Discount:
    def get_discount_factor(self, curve_id, payment_date, *, context):
        return D("0.995")


class TestMarketDataRequirements:
    def test_declares_everything_without_choosing_curves(self) -> None:
        forward = c.cash_settled(instrument(p.fixed_price(70, **QUOTE)),
                                 reference=p.average_price([JAN, MAR], currency="USD", quotation_unit="USD/bbl"),
                                 direction="buy")
        needs = md.market_data_requirements(forward, as_of=AS_OF, observations=(observed(JAN, 71),))
        assert needs.curve_key.delivery_start == date(2027, 3, 1) and needs.curve_key.location == HUB
        assert [f.name for f in needs.historical_fixings] == ["IDX-JAN"] and needs.historical_fixings[0].observed
        assert [f.name for f in needs.future_fixings] == ["IDX-MAR"]
        assert needs.future_fixings[0].role == "settlement_reference"
        assert set(needs.pricing_benchmarks) == {"IDX-JAN", "IDX-MAR"}
        assert needs.missing_curves == ("forward_curve", "discount_curve") and needs.fx_curve_ids == {}
        curves = [r.observation_type for r in needs.as_observation_requirements()]
        assert curves == ["forward_curve", "discount_curve"]
        assert all(not r.required for r in needs.as_observation_requirements())  # never contractual

    def test_fx_curve_and_conversions(self) -> None:
        euro = c.cash_settled(instrument(p.fixed_price(70, **QUOTE), settlement_currency="EUR"), reference=MAR,
                              direction="buy", fx_methodology="agreed")
        assigned = md.CurveAssignment(forward_curve_id="OIL-FWD", discount_curve_id="EUR-OIS",
                                      fx_curves={"USD/EUR": "EURUSD-FWD"})
        needs = md.market_data_requirements(euro, as_of=AS_OF, curves=assigned)
        assert needs.fx_curve_ids == {"USD/EUR": "EURUSD-FWD"} and needs.missing_curves == ()
        gallons = md.market_data_requirements(cash_forward(unit="gal"), as_of=AS_OF)
        (conversion,) = gallons.conversions
        assert conversion.to_unit == "bbl" and not conversion.contractual_factor_required
        tonnes = md.market_data_requirements(cash_forward(unit="tonne"), as_of=AS_OF)
        assert tonnes.conversions[0].contractual_factor_required  # a density must be agreed


class TestPrices:
    def test_price_concepts_stay_separate(self) -> None:
        resolved = resolve_forward(cash_forward(JAN), CTX, ResolutionInputs(observations=(observed(JAN, 78),),
                                                                             **PARTIES))
        trade = ForwardTrade(trade_id="T1", instrument=resolved.contract.instrument, party=BUYER, counterparty=SELLER,
                             direction="buy", quantity=10000, execution_method="bilateral", execution_price=D("69.5"))
        prices = md.forward_prices(resolved, trade=trade)
        assert (prices.contract_price, prices.execution_price, prices.settlement_fixing) == (70, D("69.5"), 78)
        assert prices.final_price == 70 and prices.provisional_price is None and prices.market_forward_price is None
        marked = prices.with_market_price(D("74.5"), as_of=AS_OF, source="curve")
        assert marked.market_forward_price == D("74.5") and marked.contract_price == 70
        assert prices.market_forward_price is None
        assert resolved.contract.instrument.pricing_terms.fixed_price == 70  # the contract is never touched
        with pytest.raises(ForwardValidationError):
            replace(prices, market_forward_price=D(1))  # a market price needs its observation time
        with pytest.raises(ForwardValidationError):
            md.forward_prices(resolved, trade=trade, execution_price=70)


class TestValuationInputs:
    def test_simple_forward_inputs_without_a_value(self) -> None:
        context = ForwardContext(as_of=AS_OF, forward_curve_provider=Curve(), discount_curve_provider=Discount())
        inputs = md.valuation_inputs(cash_forward(), context, inputs=ResolutionInputs(**PARTIES))
        assert (inputs.signed_quantity, inputs.contract_price, inputs.forward_price, inputs.discount_factor) == (
            10000, 70, D("74.50"), D("0.995"))
        assert inputs.payment_date == PAY and inputs.complete
        assert inputs.complexity == ("fixing_payment_date_mismatch",)
        assert not inputs.simple_formula_applicable
        assert not hasattr(inputs, "present_value")
        short = md.valuation_inputs(c.cash_settled(instrument(p.fixed_price(70, **QUOTE)), reference=MAR,
                                                   direction="sell"), CTX, inputs=ResolutionInputs(**PARTIES),
                                    forward_price=75, discount_factor=1)
        assert short.signed_quantity == -10000 and short.forward_price == 75

    def test_missing_inputs_and_flags(self) -> None:
        bare = md.valuation_inputs(cash_forward(), CTX, inputs=ResolutionInputs(**PARTIES))
        assert bare.missing == ("forward_price", "discount_factor")
        euro = c.cash_settled(instrument(p.fixed_price(70, **QUOTE), settlement_currency="EUR"), reference=MAR,
                              direction="buy", fx_methodology="agreed")
        flagged = md.valuation_inputs(euro, CTX, inputs=ResolutionInputs(**PARTIES), forward_price=74,
                                      discount_factor=1, collateralised=True)
        assert {"cross_currency", "collateral"} <= set(flagged.complexity) and "fx_forward:USD/EUR" in flagged.missing
        with pytest.raises(ForwardValidationError):
            md.valuation_inputs(cash_forward(), CTX, inputs=ResolutionInputs(**PARTIES), discount_factor=0)
        with pytest.raises(ForwardValidationError, match="forward_curve_provider"):
            ForwardContext(as_of=AS_OF, forward_curve_provider=object())

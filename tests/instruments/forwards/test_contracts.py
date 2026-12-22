"""Synthetic agreements resolved through shared pricing, observation and unit infrastructure."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.units.currencies import FXFixing
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    BenchmarkReference, CommodityReference, ForwardContext, ForwardDeliveryTerms, ForwardInstrument,
    ForwardQuantityTerms, ForwardSettlementTerms, ForwardValidationError, GradeReference, LocationReference, PartyReference,
    SpecificationReference, contracts as c,
)
from commodex.instruments.observables.types import ObservableReference, Observation, ObservationKey, ObservationValue
from commodex.instruments.payoffs.expressions import Add, Constant, ObservableValue
from commodex.instruments.forwards import pricing as p
from commodex.core.calendar.types import TimeInterval

TRADE = date(2027, 1, 1)
NOW = datetime(2027, 3, 1, tzinfo=UTC)
CTX = ForwardContext(as_of=NOW)
DAY = timedelta(days=1)
QUOTE = dict(currency="USD", quotation_unit="USD/bbl")


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


def observation(fix, price):
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=Decimal(price), unit="USD/bbl", currency="USD"),
                       published_at=NOW, status="final")


A = fixing("A", TRADE + DAY)
B = fixing("B", TRADE + 2 * DAY)
RECORDS = (observation(A, 80), observation(B, 60))


def test_running_average_is_not_a_settlement():
    terms = p.average_price([A, B], volumes=[1, 3], **QUOTE)
    progress = p.running_average(terms, context=CTX, observations=RECORDS[:1])
    assert progress.running_price == 80 and progress.final_price is None
    assert (progress.accepted_weight, progress.total_weight) == (1, 4)
    cash = c.cash_settled(instrument(method="cash"), reference=terms, direction="buy")
    assert cash.resolve(CTX, observations=RECORDS[:1]).balance is None
    assert cash.resolve(CTX, observations=RECORDS).balance.amount == -10000
    assert p.running_average(terms, context=CTX, observations=RECORDS).final_price == 65


def test_basis_currency_and_quantity_conversion():
    left = p.indexed_price(A, **QUOTE)
    right = p.indexed_price(B, currency="EUR", quotation_unit="EUR/gal")
    with pytest.raises(ForwardValidationError):
        p.basis_price(left, right, **QUOTE)
    basis = p.basis_price(left, right, pay_fx="agreed", **QUOTE)
    cash = c.cash_settled(instrument(p.fixed_price(5, **QUOTE), method="cash"), reference=basis, direction="buy")
    records = (RECORDS[0], replace(RECORDS[1], value=ObservationValue(
        value_type="decimal", value=Decimal(1), unit="EUR/gal", currency="EUR")))
    assert cash.resolve(CTX, observations=records).balance is None
    fx = FXFixing(base="EUR", quote="USD", rate=Decimal("1.5"), timestamp=NOW,
                  source="DEMO", tenor="spot", methodology="agreed")
    result = cash.resolve(CTX, observations=records, settlement_basis_fixings={"pay": fx})
    assert result.reference.unit_price == pytest.approx(Decimal(17))
    assert result.balance.amount == pytest.approx(Decimal(12000))


def test_tranche_pricing_election():
    terms = p.election_price({"spot": p.indexed_price(A, **QUOTE), "fixed": p.fixed_price(60, **QUOTE)},
                             controller="seller", window=TimeInterval(NOW - 2 * DAY, NOW),
                             allow_amendment=True, allow_cancellation=True, default="fixed")
    contract = c.deliverable(instrument(terms), direction="buy")
    first = p.PriceElection(tranche_id="1", party="seller", elected_at=NOW - DAY, choice="spot", quantity=250)
    assert contract.resolve(ForwardContext(as_of=NOW - DAY), elections=[first]).balance is None
    result = contract.resolve(CTX, elections=[first], observations=RECORDS)
    assert result.balance.amount == -65000
    changed = replace(first, quantity=500, revision=2)
    assert contract.resolve(CTX, elections=[changed, first], observations=RECORDS).balance.amount == -70000
    cancelled = replace(first, quantity=None, choice=None, revision=2)
    assert contract.resolve(CTX, elections=[first, cancelled]).balance.amount == -60000
    for bad in (replace(first, party="buyer"), replace(first, quantity=1001), replace(first, elected_at=NOW)):
        with pytest.raises(ForwardValidationError):
            contract.resolve(CTX, elections=[bad])


def test_escalation_and_index_intercept():
    annual = p.escalating_price(100, annual_rate=Decimal(".10"), years=2, cap_price=120, **QUOTE)
    assert p.resolve_forward_price(annual).unit_price == 120
    indexed = p.escalating_price(100, factors=[("cpi", 100, Decimal(".5")), (A, B, Decimal(".3"))],
                                 threshold=Decimal(".10"), **QUOTE)
    result = p.resolve_forward_price(indexed, parameters={"cpi": 110}, context=CTX, observations=RECORDS)
    assert result.unit_price == pytest.approx(Decimal("115"))
    assert not p.resolve_forward_price(indexed, parameters={"cpi": 110}, context=CTX).is_resolved
    combined = p.multi_index_price([(A, 2), (B, -1)], differential=3, **QUOTE)
    selected = p.time_tiered_price([(TRADE, annual), (NOW.date(), combined)], pricing_date=NOW.date())
    assert p.resolve_forward_price(selected, observations=RECORDS, context=CTX).unit_price == 103


def instrument(price=None, *, method="physical", currency="USD"):
    return ForwardInstrument(
        instrument_id="F", commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=1000, unit="bbl"),
        pricing_terms=price or c.fixed_price(75, **QUOTE),
        delivery_terms=ForwardDeliveryTerms(delivery_start=NOW.date(), delivery_end=NOW.date() + 5 * DAY)
        if method == "physical" else ForwardDeliveryTerms(),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=currency),
        maturity_date=NOW.date() + 5 * DAY,
    )


def test_outright_and_advance():
    contract = c.outright(instrument(), direction="buy")
    advance = Money(amount=10000, currency="USD")
    prepaid = c.prepayment(contract, due_date=TRADE + DAY, amount=advance)
    assert prepaid.resolve(CTX).balance.amount == -75000
    result = prepaid.resolve(CTX, recognised=-advance)
    assert result.delivery_quantity == 1000 and result.balance.amount == -65000
    assert contract.advance is None
    with pytest.raises(ForwardValidationError):
        c.prepayment(contract, due_date=NOW.date(), amount=advance)


def test_cash_and_ndf():
    cash = c.cash_settled(instrument(method="cash"), reference=A, direction="buy")
    assert not cash.resolve(CTX).is_resolved
    assert cash.resolve(CTX, observations=RECORDS).balance.amount == 5000
    assert cash.get_requirements().observations[0].reference_id == "A"
    assert cash.get_fixings() == (A,)
    ndf = c.non_deliverable(instrument(method="non_deliverable", currency="EUR"),
                            direction="sell", reference=A, fx_methodology="contract")
    fx = FXFixing(base="USD", quote="EUR", rate=Decimal(".90"), timestamp=NOW,
                  source="DEMO", tenor="spot", methodology="contract")
    assert ndf.resolve(CTX, observations=RECORDS).outstanding == ("fx:USD/EUR",)
    assert not ndf.resolve(CTX, observations=RECORDS, fx_fixing=replace(fx, timestamp=NOW + DAY)).is_resolved
    final = ndf.resolve(CTX, observations=RECORDS, fx_fixing=fx)
    assert final.balance.amount == -4500 and final.balance.currency == "EUR"
    assert final.delivery_quantity is None
    with pytest.raises(ForwardValidationError):
        ndf.resolve(CTX, observations=RECORDS, fx_fixing=replace(fx, methodology="other"))


@pytest.mark.parametrize("terms,expected", [
    (c.indexed_price(A, multiplier="1.5", differential=-2, **QUOTE), 118),
    (c.differential_price(A, -5, **QUOTE), 75),
    (c.average_price([A, B], weights=[1, 3], **QUOTE), 65),
    (c.basis_price(A, B, **QUOTE), 20),
    (c.formula_price(Add(ObservableValue("A", "USD/bbl"), Constant(3, "USD/bbl")), fixings=[A], **QUOTE), 83),
])
def test_contract_price(terms, expected):
    contract = c.deliverable(instrument(terms), direction="sell")
    assert not contract.resolve(CTX).is_resolved
    assert contract.get_requirements().observations
    result = contract.resolve(CTX, observations=RECORDS)
    assert result.delivery_quantity == -1000 and result.balance.amount == expected * 1000


def test_deferred_and_forward_starting():
    terms = c.floating_price(BenchmarkReference(benchmark_id="A"), **QUOTE)
    contract = c.deliverable(instrument(terms), direction="buy")
    unspecified = c.forward_starting(contract, effective_date=TRADE + 3 * DAY)
    assert unspecified.resolve(CTX, observations=RECORDS).outstanding == ("price_setting_date",)
    later = c.deferred_price(contract, determination_date=TRADE + DAY)
    start = c.forward_starting(later, effective_date=TRADE + 3 * DAY)
    assert start.instrument.pricing_terms.fixed_price is None
    assert "price_setting" in start.get_requirements().events
    early = ForwardContext(as_of=datetime(2027, 1, 1, tzinfo=UTC))
    assert start.resolve(early, observations=RECORDS).outstanding == ("price_setting",)
    assert not start.resolve(CTX).is_resolved
    assert start.resolve(CTX, observations=RECORDS).price.unit_price == 80
    with pytest.raises(ForwardValidationError):
        c.forward_starting(c.deliverable(instrument(), direction="buy"),
                           effective_date=TRADE + DAY, price_setting_date=TRADE + DAY)


def test_provisional_true_up():
    terms = c.provisional_price(70, final_terms=c.indexed_price(A, **QUOTE))
    contract = c.deliverable(instrument(terms), direction="buy")
    initial = contract.resolve(CTX, provisional=True)
    assert initial.consideration.amount == -70000
    assert not contract.resolve(CTX).is_resolved
    final = contract.resolve(CTX, observations=RECORDS, recognised=initial.consideration)
    assert final.balance.amount == -10000


def test_conditional_window_and_choices():
    point = LocationReference(location_id="PORT")
    grade = GradeReference(grade_id="LIGHT")
    contract = c.conditional(c.deliverable(instrument(), direction="buy"), condition_id="permit")
    contract = c.window(contract, NOW.date(), NOW.date() + DAY)
    contract = c.flexible(contract, quantity_range=(900, 1100), locations=[point], grades=[grade])
    assert contract.resolve(CTX).active is None
    assert contract.resolve(CTX, conditions={"permit": False}).active is False
    supplied = dict(conditions={"permit": True}, delivery_date=NOW.date(), quantity=950, location=point, grade=grade)
    assert contract.resolve(CTX, **supplied).balance.amount == -71250
    for invalid in (dict(quantity=899), dict(delivery_date=NOW.date() + 2 * DAY),
                    dict(location=LocationReference(location_id="ELSEWHERE"))):
        with pytest.raises(ForwardValidationError):
            contract.resolve(CTX, **(supplied | invalid))


def test_packages_keep_independent_obligations():
    first = c.deliverable(instrument(), direction="sell")
    other = replace(first.instrument, instrument_id="G",
                    delivery_terms=ForwardDeliveryTerms(delivery_start=NOW.date() + 7 * DAY),
                    maturity_date=NOW.date() + 7 * DAY)
    second = c.deliverable(other, direction="buy")
    package = c.multi_period("P", [first, second])
    assert [r.balance.amount for r in package.resolve(CTX)] == [75000, -75000]
    with pytest.raises(ForwardValidationError):
        c.multi_period("P", [second, first])
    with pytest.raises(ForwardValidationError):
        c.multi_commodity("M", [first, second])
    fuel = replace(other, commodity=CommodityReference(commodity_id="FUEL"),
                   specification=SpecificationReference(specification_id="FUEL-SPEC"))
    assert len(c.multi_commodity("M", [first, replace(second, instrument=fuel)]).resolve(CTX)) == 2


BUYER = PartyReference(party_id="BUYER")
SELLER = PartyReference(party_id="SELLER")
PAYMENT = dict(buyer=BUYER, seller=SELLER, payment_date=NOW.date() + 7 * DAY)


def comparison(method, direction="buy", strike=70):
    definition = replace(instrument(c.fixed_price(strike, **QUOTE), method=method),
                         quantity_terms=ForwardQuantityTerms(quantity=10000, unit="bbl"))
    if method == "physical":
        return c.deliverable(definition, direction=direction)
    return c.cash_settled(definition, direction=direction, reference=A)


def test_same_economic_difference_distinct_transfers():
    inputs = dict(observations=(observation(A, 78),), **PAYMENT)
    physical = comparison("physical").settle(CTX, **inputs)
    cash = comparison("cash").settle(CTX, **inputs)
    delivery, purchase = physical.obligations
    assert delivery.obligation_type == "physical"
    assert (delivery.quantity.quantity, delivery.quantity.unit) == (10000, "bbl")
    assert (delivery.payer_reference, delivery.receiver_reference) == (SELLER, BUYER)
    assert purchase.amount == 700000 and physical.settlement_price is None
    difference, = cash.obligations
    assert difference.obligation_type == "cash" and difference.quantity is None
    assert difference.amount == 80000 and cash.settlement_price == 78
    for result, payment, signed, kind in (
        (physical, purchase, -700000, "delivery_payment"), (cash, difference, 80000, "forward_settlement"),
    ):
        flow, = result.cashflows
        assert flow.obligation_id == payment.obligation_id and flow.cashflow_type == kind
        assert flow.amount.value * flow.direction.sign == signed
        assert flow.payment_date == payment.due_date == PAYMENT["payment_date"]


@pytest.mark.parametrize("direction,fixing,signed", [
    ("buy", 60, -100000), ("sell", 60, 100000), ("sell", 78, -80000), ("buy", -10, -800000),
])
def test_financial_payment_reversal(direction, fixing, signed):
    result = comparison("cash", direction).settle(CTX, observations=[observation(A, fixing)], **PAYMENT)
    payment, = result.obligations
    flow, = result.cashflows
    assert payment.amount == abs(signed)
    assert flow.direction.sign * payment.amount == signed
    assert payment.payer_reference == (BUYER if fixing < 70 else SELLER)
    assert payment.receiver_reference == (SELLER if fixing < 70 else BUYER)


def test_negative_physical_price_reverses_only_payment():
    result = comparison("physical", "sell", -5).settle(CTX, **PAYMENT)
    delivery, payment = result.obligations
    assert delivery.payer_reference == payment.payer_reference == SELLER
    assert delivery.receiver_reference == payment.receiver_reference == BUYER
    assert payment.amount == 50000 and result.cashflows[0].direction == "pay"


def test_zero_difference_and_missing_fixing_are_distinct():
    contract = comparison("cash")
    missing = contract.settle(CTX, **PAYMENT)
    zero = contract.settle(CTX, observations=[observation(A, 70)], **PAYMENT)
    assert missing.unresolved_requirements and missing.settlement_price is None
    assert not zero.unresolved_requirements and zero.settlement_price == 70
    assert missing.obligations == zero.obligations == ()
    assert missing.cashflows == zero.cashflows == ()

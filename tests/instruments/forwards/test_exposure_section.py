"""Section 21: contractual exposure representation."""

from __future__ import annotations

from datetime import date

import pytest

from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    GradeReference,
    PartyReference,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import exposure as ex
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.quantities.scheduled import monthly_schedule
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2026, 11, 2)
Q = {"currency": "USD", "quotation_unit": "USD/tonne"}
MERCHANT = PartyReference(party_id="MERCHANT", role="merchant")
MINE = PartyReference(party_id="MINE", role="supplier")
MILL = PartyReference(party_id="MILL", role="customer")


def kt(value) -> QuantityAmount:
    return QuantityAmount(value * 1000, "tonne")


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


def instrument(iid, *, quantity=1000, start=date(2027, 1, 1), end=date(2027, 1, 31), method="physical",
               settlement_currency="USD", grade=None, price=200):
    return ForwardInstrument(
        instrument_id=iid, commodity=CommodityReference(commodity_id="ORE"),
        specification=SpecificationReference(specification_id="ORE-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit="tonne"), pricing_terms=p.fixed_price(price, **Q),
        delivery_terms=ForwardDeliveryTerms(delivery_start=start, delivery_end=end, grade_reference=grade),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=settlement_currency),
        maturity_date=end,
    )


def physical(iid, direction="buy", **terms):
    extra = {"fx_methodology": "agreed"} if terms.get("settlement_currency", "USD") != "USD" else {}
    return c.deliverable(instrument(iid, **terms), direction=direction, **extra)


def cash(iid, reference, direction="buy", **terms):
    return c.cash_settled(instrument(iid, method="cash", **terms), reference=reference, direction=direction)


def month(m):
    return {"start": date(2027, m, 1), "end": date(2027, m, 28)}


# --------------------------------------------------------------------------- quantity and commodity


class TestQuantityAndCommodity:
    def test_quantity_and_commodity_summary(self) -> None:
        fe62 = GradeReference(grade_id="Fe62", commodity_id="ORE")
        book = [physical("B1", quantity=100000, grade=fe62), physical("S1", "sell", quantity=60000, grade=fe62),
                physical("B2", quantity=5000)]
        quantities = ex.quantity_exposures(book)
        assert [e.quantity for e in quantities] == [kt(100), kt(60), kt(5)]
        assert quantities[1].signed_quantity == -kt(60)
        assert quantities[0].uses == ("volume_risk", "credit_exposure")
        rows = ex.commodity_summary(ex.commodity_exposures(book))
        fe = next(r for r in rows if r.grade_id == "Fe62")
        assert (fe.purchases, fe.sales, fe.net) == (kt(100), kt(60), kt(40))
        assert next(r for r in rows if r.grade_id is None).purchases == kt(5)

    def test_structure_legs(self) -> None:
        def leg(leg_id, direction, buyer, seller, price):
            return st.StructureLeg(leg_id=leg_id, contract=physical(leg_id, direction, price=price), buyer=buyer,
                                   seller=seller)
        pair = st.back_to_back("B2B", leg("BUY", "buy", MERCHANT, MINE, 200), leg("SELL", "sell", MILL, MERCHANT, 210),
                               link_reference="file 14")
        records = ex.quantity_exposures(pair)
        assert [(e.leg_id, e.direction.value) for e in records] == [("BUY", "buy"), ("SELL", "sell")]


# --------------------------------------------------------------------------- 21.2 delivery periods


class TestDeliveryExposure:
    def test_pro_rata_buckets_and_ladder(self) -> None:
        straddle = physical("B1", quantity=30000, start=date(2027, 1, 15), end=date(2027, 2, 13))
        jan, feb = ex.delivery_exposures(straddle)
        assert (jan.quantity, feb.quantity) == (kt(17), kt(13))  # 17 and 13 of 30 days
        book = [physical("P-JAN", quantity=100000, **month(1)), physical("S-JAN", "sell", quantity=40000, **month(1)),
                physical("S-FEB", "sell", quantity=120000, **month(2)),
                cash("C-MAR", fixing("IDX", date(2027, 3, 31)), quantity=60000, **month(3))]
        ladder = ex.delivery_ladder(ex.delivery_exposures(book), unit="tonne")
        assert [(r.month, r.purchases, r.sales, r.net) for r in ladder] == [
            ("2027-01", kt(100), kt(40), kt(60)), ("2027-02", kt(0), kt(120), -kt(120)),
            ("2027-03", kt(60), kt(0), kt(60))]
        assert ladder[2].physical_purchases == kt(0)  # the March forward is cash settled

    def test_schedule_overrides_pro_rata(self) -> None:
        forward = physical("B1", quantity=300, start=date(2027, 1, 1), end=date(2027, 3, 31))
        schedule = monthly_schedule({(2027, 1): 50, (2027, 2): 100, (2027, 3): 150}, "tonne")
        records = ex.delivery_exposures(forward, schedules={"B1": schedule})
        assert [r.quantity.magnitude for r in records] == [50, 100, 150]
        assert records[1].delivery_end == date(2027, 2, 28)


# --------------------------------------------------------------------------- fixings, basis and currency


class TestPriceAndCurrency:
    def test_fixing_exposure(self) -> None:
        fixings = [fixing(f"IDX-{d}", date(2027, 1, d)) for d in (10, 20, 30)]
        forward = cash("C1", p.average_price(fixings, **Q), quantity=300)
        records = ex.fixing_exposures(forward, determined=["IDX-10"])
        assert [r.quantity.magnitude for r in records] == [100, 100, 100]
        waiting = ex.awaiting_price(records)
        assert [r.fixing_date for r in waiting] == [date(2027, 1, 20), date(2027, 1, 30)]
        assert ex.fixing_exposures(physical("P1")) == ()  # a fixed price awaits nothing

    def test_basis_exposure(self) -> None:
        a, b = fixing("HUB-A", date(2027, 1, 31)), fixing("HUB-B", date(2027, 1, 31))
        named = cash("C1", p.basis_price(p.indexed_price(a, **Q), p.indexed_price(b, **Q), **Q))
        (record,) = ex.basis_exposures(named)
        assert (record.pricing_reference.observable_id, record.counter_reference.observable_id) == ("HUB-A", "HUB-B")
        unnamed = ex.basis_exposures(cash("C2", p.basis_price(a, b, **Q)))
        assert len(unnamed) == 2 and all(r.counter_reference is None and r.notes for r in unnamed)
        assert ex.basis_exposures(cash("C3", a)) == ()

    def test_currency_exposure(self) -> None:
        records = ex.currency_exposures(physical("P1", quantity=1000, price=200, settlement_currency="EUR"))
        consideration, fx = records
        assert consideration.amount == Money(amount=200000, currency="USD")
        assert fx.exposure_type is ex.ForwardExposureType.FX_SETTLEMENT and fx.settlement_currency == "EUR"
        floating = ex.currency_exposures(cash("C1", fixing("IDX", date(2027, 1, 31))))
        assert len(floating) == 1 and floating[0].notes == ("fixed leg of a cash-settled forward",)


# --------------------------------------------------------------------------- outstanding after fulfilment


class TestOutstanding:
    def test_delivered_but_unpaid_is_separately_identifiable(self) -> None:
        forward = physical("P1", quantity=1000, settlement_currency="EUR")
        records = ex.outstanding_exposures(forward, delivered=QuantityAmount(1000, "tonne"),
                                           invoiced=Money(amount=200000, currency="USD"),
                                           paid=Money(amount=50000, currency="USD"))
        kinds = [r.exposure_type for r in records]
        assert ex.ForwardExposureType.OUTSTANDING_DELIVERY not in kinds
        assert kinds == [ex.ForwardExposureType.UNSETTLED_PAYMENT, ex.ForwardExposureType.FX_SETTLEMENT]
        assert records[0].amount.amount == 150000
        assert len(ex.outstanding_exposures(forward, delivered=QuantityAmount(1000, "tonne"),
                                            invoiced=Money(amount=200000, currency="USD"), fx_settled=True)) == 1

    def test_partial_delivery_and_errors(self) -> None:
        forward = physical("P1", quantity=1000)
        (record,) = ex.outstanding_exposures(forward, delivered=QuantityAmount(400, "tonne"))
        assert record.quantity == QuantityAmount(600, "tonne")
        assert record.calculation_status is ex.CalculationStatus.PARTIALLY_DETERMINED
        with pytest.raises(ForwardValidationError):
            ex.outstanding_exposures(forward, delivered=QuantityAmount(1200, "tonne"))
        with pytest.raises(ForwardValidationError):
            ex.outstanding_exposures([forward, physical("P2")])


class TestExposureOptions:
    def test_weighted_fixings_use_contract_weights(self) -> None:
        fixings = [fixing(f"IDX-{d}", date(2027, 1, d)) for d in (10, 20, 30)]
        forward = cash("C1", p.average_price(fixings, weights=[1, 2, 3], **Q), quantity=600)
        assert [r.quantity.magnitude for r in ex.fixing_exposures(forward)] == [100, 200, 300]

    def test_business_day_buckets(self) -> None:
        class Weekdays:
            def is_business_day(self, day):
                return day.weekday() < 5

        forward = physical("B1", quantity=1200, start=date(2027, 1, 25), end=date(2027, 2, 5))
        assert [r.quantity.magnitude for r in ex.delivery_exposures(forward)] == [700, 500]
        assert [r.quantity.magnitude for r in ex.delivery_exposures(forward, calendar=Weekdays())] == [600, 600]


def test_negative_invoice_is_owed_by_the_seller() -> None:
    forward = physical("NEG", quantity=1000, price=-5)
    (unpaid,) = ex.outstanding_exposures(forward, delivered=QuantityAmount(1000, "tonne"),
                                         invoiced=Money(amount=-5000, currency="USD"),
                                         paid=Money(amount=-2000, currency="USD"))
    assert unpaid.amount.amount == -3000 and unpaid.payer == "seller"
    assert unpaid.signed_amount.amount == 3000  # still to be received by the buyer
    with pytest.raises(ForwardValidationError):
        ex.outstanding_exposures(forward, invoiced=Money(amount=-5000, currency="USD"),
                                 paid=Money(amount=-6000, currency="USD"))
    with pytest.raises(ForwardValidationError):
        ex.outstanding_exposures(forward, invoiced=Money(amount=-5000, currency="USD"),
                                 paid=Money(amount=1000, currency="USD"))

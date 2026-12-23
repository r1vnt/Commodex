"""Section 19: forward freight."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import ForwardContext, ForwardValidationError
from commodex.instruments.forwards import freight as fr
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.settlement.multi_currency import (
    CurrencyConversionTerms,
)
from commodex.instruments.observables.types import Observation, ObservationValue

TRADE = date(2026, 12, 1)
NOW = datetime(2027, 4, 5, tzinfo=UTC)
CTX = ForwardContext(as_of=NOW)
CAPE = fr.VesselClass(class_id="Capesize", minimum_dwt=150000)
TC = fr.FreightRoute(route_id="CTC", vessel_class=CAPE, basis="time_charter", index_id="CTC-IDX")
C5 = fr.FreightRoute(route_id="C5", vessel_class=CAPE, basis="voyage", index_id="C5-IDX", load_region="West Australia",
                     discharge_region="Qingdao", cargo_size=QuantityAmount(170000, "tonne"))
C3 = fr.FreightRoute(route_id="C3", vessel_class=CAPE, basis="voyage", index_id="C3-IDX")
MARCH = (date(2027, 3, 10), date(2027, 3, 20), date(2027, 3, 30))


def t(value) -> QuantityAmount:
    return QuantityAmount(value, "tonne")


def observe(forward, values, unit):
    fixings = forward.reference_fixings()
    return tuple(Observation(observation_id=f.name, observable_reference=f.reference, observation_key=f.key,
                             value=ObservationValue(value_type="decimal", value=D(v), unit=unit, currency="USD"),
                             published_at=NOW, status="final") for f, v in zip(fixings, values, strict=False))


def ffa(route=TC, *, quantity=30, rate=15000, direction="buy", **extra):
    extra.setdefault("dates", MARCH)
    return fr.freight_forward("FFA-1", route, 2027, 3, quantity=quantity, contract_rate=rate, currency="USD",
                              direction=direction, trade_date=TRADE, **extra)


class Weekdays:
    def is_business_day(self, day):
        return day.weekday() < 5


# --------------------------------------------------------------------------- routes


class TestRoutes:
    def test_routes_baskets_and_worldscale(self) -> None:
        assert (TC.quantity_unit, TC.rate_unit("USD"), C5.rate_unit("USD")) == ("day", "USD/day", "USD/tonne")
        basket = fr.FreightRoute(route_id="5TC", vessel_class=CAPE, basis="time_charter", index_id="5TC-IDX",
                                 components={"C8": D(".25"), "C9": D(".25"), "C10": D(".25"), "C14": D(".25")})
        assert basket.basket_rate({"C8": 10000, "C9": 20000, "C10": 30000, "C14": 40000}) == 25000
        with pytest.raises(MissingForwardInputError):
            basket.basket_rate({"C8": 1})
        with pytest.raises(ForwardValidationError):
            fr.FreightRoute(route_id="X", vessel_class=CAPE, basis="time_charter", index_id="X", components={"A": 1,
                                                                                                         "B": 1})
        with pytest.raises(ForwardValidationError):
            fr.FreightRoute(route_id="X", vessel_class=CAPE, basis="time_charter", index_id="X", cargo_size=t(1))
        flat = fr.WorldscaleFlatRates(route_id="TD3C", currency="USD", rates={2027: 20})
        assert flat.to_rate(50, 2027) == 10
        with pytest.raises(MissingForwardInputError):
            flat.to_rate(50, 2028)
        assert CAPE.admits(180000) and not CAPE.admits(80000)

    def test_publication_dates(self) -> None:
        assert fr.publication_dates(2027, 3, dates=MARCH) == MARCH
        assert len(fr.publication_dates(2027, 3, calendar=Weekdays())) == 23
        with pytest.raises(MissingForwardInputError):
            fr.publication_dates(2027, 3)
        with pytest.raises(ForwardValidationError):
            fr.publication_dates(2027, 3, dates=[date(2027, 4, 1)])


# --------------------------------------------------------------------------- 19.1 forward freight agreements


class TestForwardFreightAgreements:
    def test_time_charter_ffa_settles_q_r_minus_k(self) -> None:
        forward = ffa()
        records = observe(forward, (14000, 16000, 18000), "USD/day")
        assert forward.contract.resolve(CTX, observations=records[:2]).balance is None  # partial month
        # 30 days x (16,000 average - 15,000) = 30,000 to the buyer.
        assert forward.contract.resolve(CTX, observations=records).balance.amount == 30000
        assert forward.settlement_amount(16000).amount == 30000
        assert ffa(direction="sell").settlement_amount(16000).amount == -30000
        assert forward.settlement_month == (2027, 3)

    def test_voyage_ffa_last_days_average(self) -> None:
        forward = ffa(C5, quantity=170000, rate=D("9.50"), last_days=2)
        assert len(forward.reference_fixings()) == 2
        records = observe(forward, (10, 11), "USD/tonne")
        assert forward.contract.resolve(CTX, observations=records).balance.amount == 170000 * (D("10.5") - D("9.5"))

    def test_route_differential(self) -> None:
        forward = ffa(C5, quantity=100000, rate=2, spread_route=C3)
        fixings = forward.reference_fixings()
        assert {f.reference.observable_id for f in fixings} == {"C5-IDX", "C3-IDX"}
        values = {"C5-IDX": 12, "C3-IDX": 9}
        records = tuple(Observation(
            observation_id=f.name, observable_reference=f.reference, observation_key=f.key,
            value=ObservationValue(value_type="decimal", value=D(values[f.reference.observable_id]),
                                   unit="USD/tonne", currency="USD"), published_at=NOW, status="final")
            for f in fixings)
        # Realised differential 3 against an agreed 2 on 100,000 t.
        assert forward.contract.resolve(CTX, observations=records).balance.amount == 100000
        with pytest.raises(ForwardValidationError):
            ffa(C5, quantity=1, rate=1, spread_route=TC)

    def test_strip_and_swap_classification(self) -> None:
        quarter = fr.freight_strip("Q2", TC, [(2027, 4), (2027, 5), (2027, 6)], quantity_per_month=30,
                                   contract_rate=15000, currency="USD", direction="buy", trade_date=TRADE,
                                   calendar=Weekdays())
        assert len(quarter.forwards) == 3 and len(quarter.strip.forwards) == 3
        assert quarter.classification.recurring_fixed_for_floating
        assert quarter.classification.suggested_family == "swaps"
        single = fr.classify_freight([ffa()])
        assert not single.recurring_fixed_for_floating and single.suggested_family is None

    def test_multi_currency_settlement(self) -> None:
        terms = CurrencyConversionTerms(quotation_currency="USD", contract_currency="USD", settlement_currency="EUR",
                                        method="fixed", rate_base="USD", rate_quote="EUR", rate=D("0.9"))
        result = ffa(settlement_currency="EUR", fx_methodology="agreed").settlement_amount(16000, conversion=terms)
        assert result.record.original.amount == 30000
        assert (result.record.converted.amount, result.record.converted.currency) == (27000, "EUR")

    def test_worldscale_and_financial_only(self) -> None:
        td3c = fr.FreightRoute(route_id="TD3C", vessel_class=fr.VesselClass(class_id="VLCC"), basis="worldscale",
                               index_id="TD3C-IDX")
        flat = fr.WorldscaleFlatRates(route_id="TD3C", currency="USD", rates={2027: 20})
        forward = fr.freight_forward("WS-1", td3c, 2027, 3, quantity=270000, contract_rate=None,
                                     worldscale_points=50, worldscale=flat, currency="USD", direction="buy",
                                     trade_date=TRADE, dates=MARCH)
        assert forward.instrument.pricing_terms.fixed_price == 10
        with pytest.raises(ForwardValidationError):
            fr.freight_forward("WS-2", td3c, 2027, 3, quantity=1, contract_rate=10, currency="USD",
                               direction="buy", trade_date=TRADE, dates=MARCH)
        with pytest.raises(ForwardValidationError):
            fr.FreightForward(contract=forward.contract, route=TC)  # day route on a tonne contract


# --------------------------------------------------------------------------- 19.2 physical transportation


class TestPhysicalTransportation:
    def test_voyage_charter(self) -> None:
        voyage = fr.ForwardVoyageCharter(
            charter_id="VC-1", vessel_class=CAPE, load_ports=("Port Hedland",), discharge_ports=("Qingdao",),
            laycan_start=date(2027, 5, 1), laycan_end=date(2027, 5, 10), cargo=t(50000), tolerance=D(".05"),
            rate_per_tonne=12, currency="USD", excluded_destinations=("Embargoed Port",),
            charter_party_reference="CP-2027-17", cargo_contract_reference="ORE-FWD-9")
        assert voyage.cargo_band() == (t(47500), t(52500))
        bill = voyage.freight(t(46000))
        assert (bill.freight.amount, bill.dead_freight.amount, bill.total.amount) == (552000, 18000, 570000)
        assert voyage.freight(t(53000)).problems
        assert len(voyage.loading_problems(loaded_on=date(2027, 5, 12), load_port="Dampier")) == 2
        assert voyage.destination_problem("Embargoed Port") and voyage.destination_problem("Qingdao") is None
        with pytest.raises(ForwardValidationError):
            fr.ForwardVoyageCharter(charter_id="VC-2", vessel_class=CAPE, load_ports=("A",), discharge_ports=("B",),
                                    laycan_start=date(2027, 5, 1), laycan_end=date(2027, 5, 10), cargo=t(1),
                                    rate_per_tonne=1, lump_sum=1, currency="USD")

    def test_time_charter_hire(self) -> None:
        charter = fr.ForwardTimeCharter(
            charter_id="TC-1", vessel_class=CAPE, delivery_start=date(2027, 6, 1), delivery_end=date(2027, 6, 15),
            delivery_place="Singapore", redelivery_places=("Singapore", "Japan"), minimum_days=35, maximum_days=45,
            hire_rate=20000, currency="USD", ballast_bonus=100000)
        plan = charter.instalments(date(2027, 6, 5), date(2027, 7, 15))
        assert [i.days for i in plan] == [15, 15, 10] and plan[1].due == date(2027, 6, 20)
        statement = charter.final_hire(delivered_on=date(2027, 6, 5), redelivered_on=date(2027, 7, 15),
                                       off_hire_days=2, paid=800000)
        assert (statement.hire.amount, statement.balance.amount) == (760000, 60000)
        assert charter.delivery_problems(delivered_on=date(2027, 6, 20), place="Singapore")
        assert len(charter.redelivery_problems(delivered_on=date(2027, 6, 5), redelivered_on=date(2027, 7, 1),
                                               place="Rotterdam")) == 2

    def test_capacity_reservation(self) -> None:
        coa = fr.FreightCapacityReservation(
            reservation_id="COA-1", mode="vessel", origin="Tubarao", destinations=("Rotterdam", "Qingdao"),
            period_start=date(2027, 1, 1), period_end=date(2027, 12, 31), total=t(600000), currency="USD",
            rate_per_unit=D("18.5"), minimum_lifting=t(150000), maximum_lifting=t(180000), maximum_liftings=4,
            unused_capacity_rate=2)
        first = fr.Lifting(lifting_id="L1", quantity=t(170000), loaded_on=date(2027, 2, 1), destination="Qingdao")
        assert coa.lifting_problems(first) == ()
        bad = fr.Lifting(lifting_id="L2", quantity=t(100000), loaded_on=date(2028, 1, 5), destination="Santos")
        assert len(coa.lifting_problems(bad, [first])) == 3
        assert coa.freight(first).amount == 170000 * D("18.5")
        open_ = coa.position([first], as_of=date(2027, 6, 1))
        assert open_.remaining == t(430000) and open_.unused_charge is None
        assert coa.position([first], as_of=date(2028, 1, 2)).unused_charge.amount == 860000


class TestFreightOptions:
    def test_weighted_average_and_flat_rate_year(self) -> None:
        forward = ffa(weights={MARCH[0]: 1, MARCH[1]: 1, MARCH[2]: 2})
        records = observe(forward, (14000, 16000, 18000), "USD/day")
        # Weighted average 16,500 against 15,000 on 30 days.
        assert forward.contract.resolve(CTX, observations=records).balance.amount == 45000
        with pytest.raises(MissingForwardInputError):
            ffa(weights={MARCH[0]: 1})
        td3c = fr.FreightRoute(route_id="TD3C", vessel_class=fr.VesselClass(class_id="VLCC"), basis="worldscale",
                               index_id="TD3C-IDX")
        flat = fr.WorldscaleFlatRates(route_id="TD3C", currency="USD", rates={2026: 18, 2027: 20})
        fixed_at_trade = fr.freight_forward("WS-1", td3c, 2027, 3, quantity=270000, contract_rate=None,
                                            worldscale_points=50, worldscale=flat, flat_rate_year=2026,
                                            currency="USD", direction="buy", trade_date=TRADE, dates=MARCH)
        assert fixed_at_trade.instrument.pricing_terms.fixed_price == 9

    def test_payment_timing_and_overage_cap(self) -> None:
        charter = fr.ForwardTimeCharter(
            charter_id="TC-1", vessel_class=CAPE, delivery_start=date(2027, 6, 1), delivery_end=date(2027, 6, 15),
            delivery_place="Singapore", redelivery_places=("Singapore",), minimum_days=35, maximum_days=45,
            hire_rate=20000, currency="USD", payment_days_before=3)
        assert charter.instalments(date(2027, 6, 5), date(2027, 7, 15))[1].due == date(2027, 6, 17)
        voyage = fr.ForwardVoyageCharter(
            charter_id="VC-1", vessel_class=CAPE, load_ports=("Port Hedland",), discharge_ports=("Qingdao",),
            laycan_start=date(2027, 5, 1), laycan_end=date(2027, 5, 10), cargo=t(50000), tolerance=D(".05"),
            rate_per_tonne=12, currency="USD", freight_on_overage=False)
        bill = voyage.freight(t(53000))
        assert bill.freight.amount == 52500 * 12 and bill.problems

"""Fixed synthetic answers, independent of the calculators under test."""
from decimal import Decimal as D
from importlib.resources import files
import json

import pytest

from commodex.instruments.payoffs import PayoffEngine, VanillaPayoff, LinearCombination, WeightedObservable
from commodex.instruments.payoffs.averaging import evaluate_asian_call_payoff, compute_weighted_average
from commodex.instruments.payoffs.barrier import UpAndOutPayoff
from commodex.instruments.payoffs.digital import evaluate_cash_or_nothing
from commodex.instruments.payoffs.enums import BoundaryTreatment
from commodex.instruments.payoffs.financing import FixedInterestPayoff
from commodex.instruments.payoffs.linear import evaluate_forward_payoff
from commodex.instruments.payoffs.lookback import FixedStrikeLookbackCallPayoff
from commodex.instruments.payoffs.physical import (
    FinalPhysicalPayoff, PhysicalSalePayoff, ProvisionalSettlementEntry, TrueUpPhysicalPayoff, PhysicalSide,
)
from commodex.instruments.payoffs.quantity import compute_deficiency_quantity
from commodex.instruments.payoffs.transportation import FinancialTransmissionRightPayoff, FTRIntervalSpec, FTRStyle
from commodex.instruments.payoffs.weather.base import evaluate_weather_structure, WeatherPayoffStructure

ROOT = files("commodex.instruments.payoffs").joinpath("reference_data")
EXPECTED = {k: D(v) for k, v in json.loads(ROOT.joinpath("synthetic/golden.json").read_text()).items()}
USD = dict(currency="USD")
TERMS = dict(strike_price=D(75), quantity=D(1000), **USD)


@pytest.mark.parametrize("case,right,price,strike", [
    ("call", "call", 90, 75), ("put", "put", 60, 75), ("atm", "call", 75, 75),
    ("negative_price", "put", -20, 10), ("negative_strike", "call", -5, -10),
])
def test_vanilla(case, right, price, strike):
    payoff = VanillaPayoff(right=right, strike=D(strike), quantity=D(1000),
                           quotation_unit="USD/bbl", quantity_unit="bbl")
    assert PayoffEngine().evaluate(payoff, {"settlement_price": D(price)}).components[0].amount == EXPECTED[case]


def test_forward_and_average():
    assert evaluate_forward_payoff(reference_price=D(80), **TERMS).value == EXPECTED["forward"]
    assert evaluate_asian_call_payoff(observations=[60, 70, 80, 90], strike_price=D(70),
                                      quantity=D(1000), **USD).value == EXPECTED["asian"]
    assert compute_weighted_average([70, 90], weights=[1, 3]).value == EXPECTED["weighted"]


def test_path_and_digital():
    for price, case in ((80, "digital"), (75, "strict")):
        assert evaluate_cash_or_nothing(settlement_price=D(price), strike_price=D(75), payout_amount=D(5000),
                                        boundary=BoundaryTreatment.STRICT, **USD).value == EXPECTED[case]
    call = VanillaPayoff(right="call", strike=75, quantity=1000)
    path = {"path": [D(80), D(110), D(89)], "settlement_price": D(89)}
    ko = UpAndOutPayoff(payoff_id="ko", path_key="path", underlying_payoff=call, barrier_level=D(100), **USD)
    assert ko.evaluate(path).value == EXPECTED["knock_out"]
    look = FixedStrikeLookbackCallPayoff(payoff_id="look", path_key="path", **TERMS)
    assert look.evaluate(path).value == EXPECTED["lookback"]


def test_curve():
    for case, weights, prices in [("calendar", [1, -1], [80, 75]), ("butterfly", [1, -2, 1], [80, 78, 77])]:
        spread = LinearCombination(tuple(WeightedObservable(f"M{i}", w) for i, w in enumerate(weights)))
        assert spread.evaluate(observations={f"M{i}": D(p) for i, p in enumerate(prices)}).value == EXPECTED[case]
    ratio = WeightedObservable("N", 1) / WeightedObservable("D", 1)
    assert ratio.evaluate(observations={"N": D(90), "D": D(60)}).value == EXPECTED["ratio"]


def test_transmission_rights():
    interval = FTRIntervalSpec(interval_id="H", source_price_key="S", sink_price_key="K", quantity=D(100))
    for style in (FTRStyle.OBLIGATION, FTRStyle.OPTION):
        payoff = FinancialTransmissionRightPayoff(payoff_id="ftr", quantity_unit="MWh", ftr_style=style,
                                                   intervals=(interval,), **USD)
        assert payoff.evaluate({"S": D(60), "K": D(40)}).value == EXPECTED[f"ftr_{style.value}"]


def test_physical_and_financing():
    interest = FixedInterestPayoff(payoff_id="i", principal=D(100000), fixed_rate=D("0.05"),
                                   day_count_convention="ACT/360", accrual_fraction=D("0.25"), **USD)
    assert interest.evaluate({}).value == EXPECTED["interest"]
    assert compute_deficiency_quantity(D(4200), D(5000)) == EXPECTED["deficiency"]
    assert evaluate_weather_structure(D(500), D(450), D(20), WeatherPayoffStructure.CALL) == EXPECTED["hdd"]
    terms = dict(commodity_reference="crude", quantity_unit="bbl", **USD)
    sale = PhysicalSalePayoff(payoff_id="oil", quantity_key="q", contract_price=D(75), **terms)
    assert sale.evaluate_physical({"q": D(1000)}).invoice_value == EXPECTED["invoice"]
    final = FinalPhysicalPayoff(payoff_id="fin", underlying_physical=sale, **terms)
    correction = TrueUpPhysicalPayoff(payoff_id="tu", final_payoff=final, side=PhysicalSide.SELLER, **USD)
    prior = ProvisionalSettlementEntry(settlement_id="1", recognised_amount=D(1000000), amount_paid=D(1000000))
    result = correction.evaluate_true_up({"q": D(14000), "provisional_entries": (prior,)})
    assert result.obligation_correction == EXPECTED["true_up"]

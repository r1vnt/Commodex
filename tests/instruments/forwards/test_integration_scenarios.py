"""Section 30: end-to-end forward scenarios.

Each scenario builds a forward through the factory or sector classes, resolves
it with the shared engine and checks the contractual outcome: obligations,
cashflows, exposures and the sector-specific calculation. Everything is
synthetic and runs without live data access.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from importlib.resources import files

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import gas_days as gas
from commodex.core.calendar.physical.power_delivery import (
    create_power_convention,
    load_product,
)
from commodex.core.calendar.types import TimeInterval, UTCTimestamp
from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.core.units import Q_
from commodex.core.units.currencies import FXFixing
from commodex.instruments.base.references import GradeReference
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardValidationError,
)
from commodex.instruments.forwards import agriculture as a
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import energy as e
from commodex.instruments.forwards import environmental as env
from commodex.instruments.forwards import exposure as ex
from commodex.instruments.forwards import freight as fr
from commodex.instruments.forwards import industrial as ind
from commodex.instruments.forwards import lifecycle as lc
from commodex.instruments.forwards import metals as m
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import settlement as s
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards.adapters import ForwardRecordProvider, adapt_record
from commodex.instruments.forwards.contracts import PriceFixing
from commodex.instruments.forwards.delivery import (
    CargoTerms,
    DeliveryWindow,
    DestinationRestriction,
    ForwardDelivery,
    RegistryTerms,
    RegistryUnits,
    WarehouseTerms,
    WindowKind,
    cargo_obligation,
    delivery_month,
    record_registry_transfer,
    record_warehouse_transfer,
    registry_obligation,
    warehouse_obligation,
)
from commodex.instruments.forwards.delivery.status import ForwardDeliveryStatus
from commodex.instruments.forwards.factory import ForwardFactory
from commodex.instruments.forwards.flexibility import (
    VolumeElection,
    VolumeFlexibility,
    VolumeLimit,
    resolve_volume_elections,
)
from commodex.instruments.forwards.generation import forward
from commodex.instruments.forwards.pricing.formula import get_fixings
from commodex.instruments.forwards.quantities import (
    FlowRate,
    QuantityAmount,
    QuantityLedger,
    RateSegment,
)
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.forwards.results import ComponentStatus as S
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)
from commodex.instruments.spot.quantities import CalorificBasis

TRADE = date(2026, 11, 2)
BUYER = PartyReference(party_id="SYNTHETIC.BUYER", role="buyer")
SELLER = PartyReference(party_id="SYNTHETIC.SELLER", role="seller")
KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
PERIOD_CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = {"published_at": KNOWN, "recorded_at": KNOWN, "effective_from": date(2026, 1, 1)}
USD_BBL = {"currency": "USD", "quotation_unit": "USD/bbl"}
EUR_MWH = {"currency": "EUR", "quotation_unit": "EUR/MWh"}
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def no_live_data(monkeypatch):
    """Every scenario must run offline: any attempt to open a network connection fails the test."""
    import socket

    def refuse(*_args, **_kwargs):
        raise AssertionError("A forward scenario tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def ctx(*args) -> ForwardContext:
    return ForwardContext(as_of=at(*args))


def q(value, unit) -> QuantityAmount:
    return QuantityAmount(value, unit)


def fixing(name, day) -> PriceFixing:
    return PriceFixing(name=name, reference=ObservableReference(observable_id=f"SYNTHETIC.{name}"),
                       key=ObservationKey(observation_date=day))


def observed(fix, value, *, unit, currency="USD") -> Observation:
    published = datetime.combine(fix.key.observation_date + DAY, time(18), UTC)
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=D(value), unit=unit, currency=currency),
                       published_at=published, status="final")


def inputs(**terms) -> ResolutionInputs:
    return ResolutionInputs(buyer=BUYER, seller=SELLER, **terms)


def delivery(start, end, **terms) -> ForwardDeliveryTerms:
    return ForwardDeliveryTerms(delivery_start=start, delivery_end=end, **terms)


def common(iid, quantity, pricing, start=None, end=None, **terms) -> dict:
    """Definition arguments shared by every scenario."""
    values = {"instrument_id": iid, "trade_date": TRADE, "specification": f"SYNTHETIC.{iid}.SPEC",
              "quantity": quantity, "maturity_date": end or terms.pop("maturity", None)}
    if pricing is not None:
        values["pricing"] = pricing
    if start is not None:
        values["delivery"] = delivery(start, end)
    values.update(terms)
    return values


def balance(result) -> D | None:
    amount = result.settlement.balance
    return None if amount is None else amount.amount


APRIL = (date(2027, 4, 1), date(2027, 4, 30))


def cargo(iid, quantity=None) -> CargoTerms:
    loading = DeliveryWindow("LOAD", at(2027, 4, 10), at(2027, 4, 20), WindowKind.LOADING)
    return CargoTerms(f"{iid}-CARGO", iid, delivery_month(2027, 4), loading, quantity or q(650_000, "bbl"),
                      "SYNTHETIC.LOAD-TERMINAL",
                      tolerance=QuantityToleranceRule.symmetric_percentage(D("0.05")),
                      destinations=DestinationRestriction(prohibited=frozenset({"EMBARGOED"})))


# =========================================================================== crude oil


def test_s01_fixed_price_crude_forward_delivery_and_consideration() -> None:
    crude = ForwardFactory.crude_oil(direction="buy", form="cargo", cargo=cargo("S01"),
                                     **common("S01", (650_000, "bbl"), p.fixed_price(75, **USD_BBL), *APRIL))
    assert crude.check_quantity(q(640_000, "bbl")).within  # inside the 5% cargo tolerance
    result = resolve_forward(crude, ctx(2027, 3, 1), inputs(payment_date=date(2027, 5, 10)))
    assert result.status is S.RESOLVED and result.pricing.unit_price == 75
    assert balance(result) == -48_750_000
    delivery_obligation, payment = result.obligations
    assert delivery_obligation.quantity.quantity == 650_000 and payment.due_date == date(2027, 5, 10)
    (flow,) = result.cashflows.items
    assert flow.payer == BUYER and flow.amount.value == 48_750_000


def test_s02_cash_settled_crude_forward_final_fixing_and_direction() -> None:
    final = fixing("DATED", date(2027, 4, 30))
    reference = p.indexed_price(final, **USD_BBL)
    short = ForwardFactory.crude_oil(direction="sell", reference=reference, form="cash_settled",
                                     **common("S02", (650_000, "bbl"), p.fixed_price(75, **USD_BBL),
                                              maturity=date(2027, 4, 30)))
    api = forward(short, inputs=inputs(payment_date=date(2027, 5, 5)))
    waiting = api.resolve(ctx(2027, 4, 15))
    assert balance(waiting) is None and waiting.settlement.status is S.PARTIAL  # agreed price known, fixing not
    assert waiting.delivery.status is S.NOT_APPLICABLE
    assert [n.need_id for n in api.required_observables(ctx(2027, 4, 15)) if not n.satisfied] == [
        "fixing:DATED"]
    settled = api.resolve(ctx(2027, 5, 2), inputs(payment_date=date(2027, 5, 5),
                                                  observations=(observed(final, 78, unit="USD/bbl"),)))
    assert settled.pricing.settlement_price == 78
    assert balance(settled) == -1_950_000  # the short pays 650,000 x (78 - 75)
    (flow,) = settled.cashflows.items
    assert flow.payer == SELLER and flow.amount.value == 1_950_000


def test_s03_average_price_oil_forward_multiple_observations() -> None:
    days = (date(2027, 4, 5), date(2027, 4, 6), date(2027, 4, 7))
    fixings = tuple(fixing(f"BRENT-{d:%d}", d) for d in days)
    contract = ForwardFactory.average_price(fixings=fixings, direction="buy", contract_price=75, commodity="CRUDE",
                                            **USD_BBL, **common("S03", (100_000, "bbl"), None,
                                                                maturity=date(2027, 4, 30)))
    records = [observed(f, v, unit="USD/bbl") for f, v in zip(fixings, (74, 76, 81), strict=True)]
    partial = resolve_forward(contract, ctx(2027, 4, 9), inputs(payment_date=date(2027, 5, 5),
                                                               observations=tuple(records[:2])))
    assert partial.pricing.pending_fixings == (fixings[2].name,) and balance(partial) is None
    final = resolve_forward(contract, ctx(2027, 4, 9), inputs(payment_date=date(2027, 5, 5),
                                                             observations=tuple(records)))
    assert final.pricing.settlement_price == 77 and balance(final) == 200_000
    assert len([x for x in final.exposures if x.exposure_type == "fixing"]) == 3


def test_s04_floating_price_cargo_forward_open_benchmark_known_delivery() -> None:
    dated = fixing("DATED", date(2027, 4, 15))
    crude = ForwardFactory.crude_oil(direction="buy", form="cargo", cargo=cargo("S04"),
                                     **common("S04", (650_000, "bbl"), p.differential_price(dated, "-1.25", **USD_BBL),
                                              *APRIL))
    open_price = resolve_forward(crude, ctx(2027, 3, 1), inputs(payment_date=date(2027, 5, 10)))
    assert open_price.pricing.status is S.PARTIAL and open_price.pricing.differential == D("-1.25")
    assert open_price.delivery.status is S.RESOLVED
    assert [o.obligation_id for o in open_price.obligations] == ["S04:1:delivery"]
    assert open_price.cashflows.items == ()
    priced = resolve_forward(crude, ctx(2027, 4, 20), inputs(payment_date=date(2027, 5, 10),
                                                            observations=(observed(dated, 80, unit="USD/bbl"),)))
    assert priced.pricing.unit_price == D("78.75") and balance(priced) == D("-51187500.00")


# =========================================================================== natural gas


@pytest.fixture
def eu_gas():
    return gas.european_gas_convention(**META)


HUB = e.GasDeliveryPoint(hub="SYNTHETIC.HUB")
OCTOBER = (date(2027, 10, 1), date(2027, 10, 31))


def test_s05_hub_gas_forward_gas_days_and_flow_rate(eu_gas) -> None:
    month = ForwardFactory.natural_gas(direction="buy", tenor=e.GasTenor(kind="month", year=2027, month=10),
                                       convention=eu_gas, delivery_point=HUB, flow_rate=FlowRate(10, "MW"),
                                       **common("S05", (7_450, "MWh"), p.fixed_price(30, **EUR_MWH), *OCTOBER))
    days = month.gas_days(PERIOD_CONTEXT)
    assert len(days) == 31
    hours = {label: (i.end.value - i.start.value) / timedelta(hours=1) for label, i in days}
    assert hours[date(2027, 10, 30)] == 25  # the clock change falls inside this gas day
    assert month.scheduled_quantity(PERIOD_CONTEXT) == q(7_450, "MWh")  # 745 hours x 10 MW
    assert len(month.delivery_ledger("S05-OBL", PERIOD_CONTEXT).requirements) == 31
    result = resolve_forward(month, ctx(2027, 9, 1), inputs(payment_date=date(2027, 11, 20)))
    assert balance(result) == -223_500 and result.cashflows.items[0].currency == "EUR"


def test_s06_seasonal_gas_strip_variable_quantities(eu_gas) -> None:
    def season(name, start, end, daily):
        tenor = e.GasTenor(kind="custom_strip", day=start, end=end + DAY)
        probe = e.NaturalGasForward(contract=ForwardFactory.deliverable(direction="buy", commodity="NG", **common(
            f"S06-{name}", (1, "MWh"), p.fixed_price(30, **EUR_MWH), start, end)), tenor=tenor, convention=eu_gas,
            delivery_point=HUB, daily_quantity=q(daily, "MWh"))
        total = probe.scheduled_quantity(PERIOD_CONTEXT)
        sized = ForwardFactory.natural_gas(direction="buy", tenor=tenor, convention=eu_gas, delivery_point=HUB,
                                           daily_quantity=q(daily, "MWh"), **common(
                                               f"S06-{name}", (total.magnitude, "MWh"), p.fixed_price(30, **EUR_MWH),
                                               start, end))
        return st.StructureLeg(leg_id=name, contract=sized.contract, buyer=BUYER, seller=SELLER), total

    summer, summer_total = season("SUMMER", date(2027, 4, 1), date(2027, 9, 30), 240)
    winter, winter_total = season("WINTER", date(2027, 10, 1), date(2028, 3, 31), 480)
    assert (summer_total, winter_total) == (q(183 * 240, "MWh"), q(183 * 480, "MWh"))
    seasons = (st.Season("summer", date(2027, 4, 1), date(2027, 9, 30)),
               st.Season("winter", date(2027, 10, 1), date(2028, 3, 31)))
    package = st.seasonal_package("S06", {"summer": [summer], "winter": [winter]}, seasons=seasons)
    resolved = resolve_forward(package, ctx(2027, 3, 1), inputs(payment_date=date(2028, 4, 20)))
    assert [balance(leg) for leg in resolved.legs] == [-1_317_600, -2_635_200]
    assert len(resolved.obligations) == 4  # a delivery and a payment for each season


def test_s07_gas_basis_forward_two_benchmarks() -> None:
    hub_a, hub_b = fixing("HUB-A", date(2027, 10, 29)), fixing("HUB-B", date(2027, 10, 29))
    contract = ForwardFactory.basis(reference_a=hub_a, reference_b=hub_b, contract_basis="1.50", direction="buy",
                                    commodity="NG", **EUR_MWH, **common("S07", (10_000, "MWh"), None,
                                                                         maturity=date(2027, 10, 31)))
    waiting = resolve_forward(contract, ctx(2027, 10, 1), inputs(payment_date=date(2027, 11, 5)))
    assert set(waiting.pricing.pending_fixings) == {"HUB-A", "HUB-B"}
    records = (observed(hub_a, 32, unit="EUR/MWh", currency="EUR"),
               observed(hub_b, 30, unit="EUR/MWh", currency="EUR"))
    settled = resolve_forward(contract, ctx(2027, 11, 1), inputs(payment_date=date(2027, 11, 5),
                                                                observations=records))
    assert settled.pricing.settlement_price == 2 and balance(settled) == 5_000  # 10,000 x (2.00 - 1.50)


# =========================================================================== LNG


HV_LNG = e.HeatingValue(measurement_reference="SYNTHETIC.DISCHARGE-GC", value=D("54.5"), energy_unit="MJ",
                        per_unit="kg", basis=CalorificBasis.GCV_HHV)


def test_s08_lng_cargo_energy_conversion_and_provisional_settlement() -> None:
    lng = ForwardFactory.lng(
        direction="buy", cargo=cargo("S08", q(170_000, "m^3")), basis="des", contracted_capacity=q(170_000, "m^3"),
        boil_off=e.BoilOffAllowance(daily_rate="0.0015", excess_for_account_of="SELLER", reference="SPA 12"),
        **common("S08", (3_400_000, "MMBtu"), p.fixed_price(10, currency="USD", quotation_unit="USD/MMBtu"), *APRIL))
    measured = lng.quantities(loaded_mass=q(72_000, "t"), discharged_mass=q(70_000, "t"))
    assert measured.boil_off == q(2_000, "t")
    assert lng.payable_energy(measured, HV_LNG, target_unit="GJ").payable_energy == q(3_815_000, "GJ")
    assert lng.assess_boil_off(measured, voyage_days=15).excess == q(380, "t")
    provisional = lng.provisional_invoice(q(3_400_000, "MMBtu"), D("10.00"))
    final = lng.final_invoice(replace(measured, payable_energy=q(3_500_000, "MMBtu")), D("10.20"),
                              provisional=provisional)
    assert final.amount_due == Money(amount=1_700_000, currency="USD") and final.supersedes is provisional
    result = resolve_forward(lng, ctx(2027, 3, 1), inputs(payment_date=date(2027, 5, 10)))
    assert balance(result) == -34_000_000  # the contracted cargo before measurement


# =========================================================================== electricity


@pytest.fixture
def utc_power():
    return create_power_convention("SYNTHETIC.POWER", timezone="UTC", resolution=timedelta(hours=1), **META)


POINT = e.PowerSettlementPoint(location_id="SYNTHETIC.ZONE-A", location_type="zone", bidding_zone="SYNTHETIC.ZONE-A")
JANUARY = (date(2027, 1, 1), date(2027, 1, 31))


def power(convention, product, mwh, price, tenor="2027-01", period=JANUARY, iid="PWR", **terms):
    return ForwardFactory.electricity(direction="buy", product=product, convention=convention, tenor=tenor,
                                      settlement_point=POINT, commodity="POWER",
                                      **terms, **common(iid, (mwh, "MWh"), p.fixed_price(price, **EUR_MWH), *period))


def test_s09_baseload_power_interval_delivery_and_energy(utc_power) -> None:
    base = power(utc_power, "baseload", 7_440, 80, power=FlowRate(10, "MW"), iid="S09")
    assert base.contracted_energy(PERIOD_CONTEXT) == q(7_440, "MWh")  # 31 days x 24 h x 10 MW
    assert len(base.schedule(PERIOD_CONTEXT).intervals) == 744
    result = resolve_forward(base, ctx(2026, 12, 15), inputs(payment_date=date(2027, 2, 20)))
    assert balance(result) == -595_200


PEAK = load_product("SYNTHETIC.MARKET.PEAK", kind="peakload", weekdays=(0, 1, 2, 3, 4),
                    time_windows=((time(8), time(20)),))


def test_s10_peakload_power_market_defined_calendar(utc_power) -> None:
    peak = power(utc_power, "peakload", 2_520, 95, power=FlowRate(10, "MW"), peak_product=PEAK, iid="S10")
    assert peak.contracted_energy(PERIOD_CONTEXT) == q(21 * 12 * 10, "MWh")  # 21 weekdays x 12 peak hours
    off = power(utc_power, "off_peak", 4_920, 60, power=FlowRate(10, "MW"), peak_product=PEAK, iid="S10-OFF")
    assert peak.contracted_energy(PERIOD_CONTEXT) + off.contracted_energy(PERIOD_CONTEXT) == q(7_440, "MWh")
    with pytest.raises(ForwardValidationError, match="own peak product"):
        power(utc_power, "peakload", 2_520, 95, power=FlowRate(10, "MW"), iid="S10-BAD")
    assert balance(resolve_forward(peak, ctx(2026, 12, 15), inputs(payment_date=date(2027, 2, 20)))) == -239_400


def test_s11_shaped_power_time_varying_profile(utc_power) -> None:
    day = (date(2027, 1, 4), date(2027, 1, 4))
    shape = (RateSegment(TimeInterval(at(2027, 1, 4), at(2027, 1, 4, 12)), FlowRate(5, "MW"), "night-morning"),
             RateSegment(TimeInterval(at(2027, 1, 4, 12), at(2027, 1, 5)), FlowRate(15, "MW"), "afternoon-evening"))
    shaped = power(utc_power, "shaped", 240, 70, tenor="2027-01-04", period=day, power=shape, iid="S11")
    by_hour = shaped.delivery(PERIOD_CONTEXT)
    assert shaped.contracted_energy(PERIOD_CONTEXT) == q(240, "MWh")  # 12 x 5 + 12 x 15
    amounts = [item.amount for item in by_hour.intervals]
    assert amounts[0] == q(5, "MWh") and amounts[-1] == q(15, "MWh")
    assert balance(resolve_forward(shaped, ctx(2026, 12, 15), inputs(payment_date=date(2027, 1, 20)))) == -16_800


def test_s12_negative_price_power_reverses_the_payment(utc_power) -> None:
    negative = power(utc_power, "baseload", 7_440, -5, power=FlowRate(10, "MW"), iid="S12")
    result = resolve_forward(negative, ctx(2026, 12, 15), inputs(payment_date=date(2027, 2, 20)))
    assert result.pricing.unit_price == -5 and balance(result) == 37_200  # the buyer receives
    (consideration,) = [x for x in result.exposures if x.exposure_type == "currency"]
    assert consideration.amount.amount == -37_200 and consideration.payer == "seller"  # the reversal is in the sign
    assert consideration.signed_amount.amount == 37_200  # received by the buyer
    assert "seller to the buyer" in consideration.notes[-1]
    (flow,) = result.cashflows.items
    assert flow.payer == SELLER and flow.receiver == BUYER and flow.amount.value == 37_200
    with pytest.raises(ForwardValidationError, match="excludes negative prices"):
        power(utc_power, "baseload", 7_440, -5, power=FlowRate(10, "MW"), iid="S12-X",
              negative_prices_permitted=False)


# =========================================================================== metals

USD_T = {"currency": "USD", "quotation_unit": "USD/tonne"}
MARCH = (date(2027, 3, 1), date(2027, 3, 31))


def test_s13_copper_forward_grade_and_warehouse_transfer() -> None:
    prompt = date(2027, 3, 17)
    terms = m.MetalDeliveryTerms(kind="exact_date", prompt_dates=(prompt,), warehouse_delivery=True,
                                 locations=frozenset({"SYNTHETIC.WH-ROT"}), partial_permitted=True)
    contract = ForwardFactory.deliverable(direction="buy", commodity="COPPER", **common(
        "S13", (100, "tonne"), p.fixed_price(9400, **USD_T), maturity=prompt,
        delivery=delivery(prompt, prompt, grade_reference=GradeReference(grade_id="SYNTHETIC.CU-GRADE-A"))))
    copper = m.BaseMetalForward(contract=contract, metal="copper", shape="cathode", lot_size=q(25, "tonne"),
                                delivery=terms)
    assert copper.lots(q(100, "tonne")) == 4
    copper.check_warehouse("SYNTHETIC.WH-ROT")
    with pytest.raises(ForwardValidationError):
        copper.check_warehouse("SYNTHETIC.WH-OTHER")
    result = resolve_forward(copper, ctx(2027, 3, 1), inputs(payment_date=date(2027, 3, 24)))
    assert balance(result) == -940_000 and result.obligations[0].quantity.quantity == 100
    warehouse = WarehouseTerms("SYNTHETIC.WH-ROT", brand_or_grade="SYNTHETIC.CU-GRADE-A")
    window = DeliveryWindow("S13-W", at(2027, 3, 17), at(2027, 3, 18))
    transfer = record_warehouse_transfer(
        ForwardDelivery.open(warehouse_obligation("S13-WH", "S13", q(100, "t"), window, warehouse)), warehouse,
        delivery_id="S13-WARRANT", entitlement_reference="SYNTHETIC.WARRANT-1", quantity=q(100, "t"),
        transferred_at=at(2027, 3, 17, 10), source_id="SYNTHETIC.WAREHOUSE")
    assert transfer.status(as_of=at(2027, 3, 18)) is ForwardDeliveryStatus.ACCEPTED  # title passes on transfer


def bar(bar_id, fineness):
    return m.BullionBar(bar_id=bar_id, gross_weight=m.MetalMass(400, "troy_ounce"),
                        assay=m.BullionAssay(name="SYNTHETIC.LAB", primary_metal="Au", fineness=D(fineness),
                                             payable_factor=1))


def test_s14_gold_forward_fine_weight_and_account_type() -> None:
    contract = ForwardFactory.deliverable(direction="buy", commodity="GOLD", **common(
        "S14", (800, "troy_ounce"), p.fixed_price(2000, currency="USD", quotation_unit="USD/troy_ounce"), *MARCH))
    spec = m.BarSpecification(bar_type="large", minimum_fineness=D(".995"), minimum_gross=q(350, "troy_ounce"),
                              maximum_gross=q(430, "troy_ounce"), approved_refiners=frozenset({"SYNTHETIC.REFINER"}))
    allocated = m.PreciousMetalForward(contract=contract, metal="Au", account_type="allocated",
                                       bar_specification=spec)
    bars = (bar("B1", ".995"), bar("B2", ".9999"))
    assert allocated.check_bars(bars, refiners={"B1": "SYNTHETIC.REFINER", "B2": "SYNTHETIC.REFINER"}) == {}
    assert allocated.fine_weight(bars).magnitude == D("797.96")  # 398 + 399.96 fine ounces
    with pytest.raises(ForwardValidationError):  # unallocated metal has no bars and needs an account
        m.PreciousMetalForward(contract=contract, metal="Au", account_type="unallocated", bar_specification=spec)
    assert balance(resolve_forward(allocated, ctx(2027, 2, 1), inputs(payment_date=date(2027, 3, 31)))) == -1_600_000


def test_s15_metal_concentrate_assay_payable_metal_and_charges() -> None:
    concentrate = ForwardFactory.metal_concentrate(
        direction="buy", treatment_charge_per_dry_tonne=10, provisional_fraction=D(".9"),
        components=(m.PayableComponent(component="Cu", payable_fraction=".96", refining_charge_per_payable_tonne=50),
                    m.PayableComponent(component="Ag", payable_fraction=".8", refining_charge_per_payable_tonne=1000)),
        impurity_penalties=(m.ImpurityPenalty("As", D(".005"), Q_(D(5), "USD/tonne")),), commodity="CU-CONC",
        **common("S15", (100, "tonne"), p.fixed_price(8000, **USD_T), *MARCH))
    prices = {"Cu": Q_(D(8000), "USD/tonne"), "Ag": Q_(D(500), "USD/kg")}

    def assay(stage):
        return m.ConcentrateAssay(assay_id=f"SYNTHETIC.LAB-{stage}", lot_id="LOT", stage=stage, moisture_fraction="0.1",
                                  composition=m.ElementComposition({"Cu": D(".25"), "Ag": D(".001"), "As": D(".007")}))

    record = concentrate.settle(assay("final"), wet_tonnes=100, prices=prices)
    assert (record.dry_tonnes, record.payable_kg) == (90, {"Cu": 21600, "Ag": 72})
    assert (record.gross_value.amount, record.deductions.amount, record.net_value.amount) == (208800, 2142, 206658)
    provisional = concentrate.provisional_invoice(assay("provisional"), wet_tonnes=100, prices=prices)
    final = concentrate.final_invoice(assay("final"), wet_tonnes=100, prices=prices, provisional=provisional)
    assert final.amount_due.amount == D("20665.8")
    result = resolve_forward(concentrate, ctx(2027, 2, 1), inputs(payment_date=date(2027, 4, 15)))
    assert result.obligations[0].quantity.quantity == 100  # the wet tonnes to deliver


# =========================================================================== agriculture

USD_BU = {"currency": "USD", "quotation_unit": "USD/bushel"}
HARVEST = (date(2027, 9, 1), date(2027, 10, 31))


def test_s16_wheat_forward_crop_year_bushel_weight_and_quality() -> None:
    wheat = a.GrainForward(
        contract=ForwardFactory.deliverable(direction="buy", commodity="WHEAT", **common(
            "S16", (5000, "bushel"), p.fixed_price("4.50", **USD_BU), *HARVEST)),
        grain="wheat", crop_year=2027, bushel_weight=q(60, "lb"),
        moisture=a.MoistureShrink(base_pct=15, shrink_per_point=D("1.3"), rejection_pct=20),
        protein=a.ProteinSchedule(base_pct=12, step_pct=D(".5"), premium_per_step=2, discount_per_step=3))
    assert abs(wheat.to_mass(q(5000, "bushel")).magnitude - D("136.077711")) < D("0.00001")
    assert wheat.payable_quantity(q(1000, "tonne"), moisture_pct=17) == q(974, "tonne")
    assert wheat.protein_adjustment(D("13.2")) == 4 and wheat.protein_adjustment(D("11.4")) == -3
    with pytest.raises(ForwardValidationError):
        wheat.payable_quantity(q(1000, "tonne"), moisture_pct=21)
    result = resolve_forward(wheat, ctx(2027, 8, 1), inputs(payment_date=date(2027, 11, 10)))
    assert balance(result) == -22_500


def test_s17_agricultural_basis_fixed_differential_deferred_benchmark() -> None:
    contract = a.BasisContract(contract_id="S17", delivery_obligation_id="S17-DEL", reference_contract="SYNTHETIC.ZWH27",
                               quantity=q(5000, "bushel"), currency="USD", delivery_start=date(2027, 2, 1),
                               delivery_end=date(2027, 2, 28), basis=D("-0.30"), pricing_deadline=at(2027, 1, 31))
    assert a.basis_position(contract, (), as_of=at(2026, 12, 1)).status == "basis_fixed"
    pricings = tuple(a.ReferencePricing(pricing_id=pid, priced_at=when, quantity=q(n, "bushel"), price=D(price),
                                        reference_contract="SYNTHETIC.ZWH27")
                     for pid, n, price, when in (("P1", 3000, "4.50", at(2026, 12, 5)),
                                                 ("P2", 2000, "4.60", at(2027, 1, 10))))
    partial = a.basis_position(contract, pricings[:1], as_of=at(2026, 12, 31))
    assert partial.status == "partially_priced" and partial.purchase_price is None
    full = a.basis_position(contract, pricings, as_of=at(2027, 1, 31))
    assert (full.reference_price, full.purchase_price) == (D("4.54"), D("4.24"))
    # The same commitment as a forward: the basis is agreed, the benchmark is observed later.
    reference = fixing("ZWH27", date(2027, 1, 31))
    physical = ForwardFactory.deliverable(direction="buy", commodity="WHEAT", **common(
        "S17-FWD", (5000, "bushel"), p.differential_price(reference, "-0.30", **USD_BU), date(2027, 2, 1),
        date(2027, 2, 28)))
    open_price = resolve_forward(physical, ctx(2027, 1, 15), inputs(payment_date=date(2027, 3, 10)))
    assert open_price.pricing.differential == D("-0.30") and balance(open_price) is None
    priced = resolve_forward(physical, ctx(2027, 2, 2), inputs(
        payment_date=date(2027, 3, 10), observations=(observed(reference, "4.54", unit="USD/bushel"),)))
    assert priced.pricing.unit_price == D("4.24") and balance(priced) == D("-21200.00")


def test_s18_coffee_forward_shipment_period_and_grade() -> None:
    kc = fixing("KCK27", date(2027, 2, 26))
    coffee = a.CoffeeForward(
        contract=ForwardFactory.deliverable(direction="buy", commodity="COFFEE", **common(
            "S18", (37_500, "lb"), p.differential_price(kc, "0.25", currency="USD", quotation_unit="USD/lb"),
            *MARCH)),
        species="arabica", grade="SHB EP", origins=frozenset({"GT"}), shipment_start=date(2027, 3, 1),
        shipment_end=date(2027, 3, 31), differential=D("0.25"), reference_contract="SYNTHETIC.KCK27",
        screen_size=17, maximum_defects=8)
    assert coffee.physical_price(D("2.10")) == D("2.35")
    assert coffee.grade_problems(screen_size=16, defects=10) == ("screen 16 is below 17", "10 defects exceed 8")
    with pytest.raises(ForwardValidationError):
        coffee.check_shipment(date(2027, 4, 2))  # outside the forward shipment period
    priced = resolve_forward(coffee, ctx(2027, 3, 1), inputs(
        payment_date=date(2027, 4, 15), observations=(observed(kc, "2.10", unit="USD/lb"),)))
    assert priced.pricing.unit_price == D("2.35") and balance(priced) == D("-88125.00")


# =========================================================================== industrial


def test_s19_fertiliser_forward_future_cargo_and_composition() -> None:
    contract = ForwardFactory.deliverable(direction="buy", commodity="UREA", **common(
        "S19", (30_000, "tonne"), p.fixed_price(400, **USD_T), date(2027, 3, 1), date(2027, 5, 31)))
    urea = ind.FertiliserForward(contract=contract, product="urea", guaranteed=ind.NutrientAnalysis(N=46),
                                 season="Spring-27", season_start=date(2027, 2, 1), season_end=date(2027, 6, 30))
    assert urea.nutrient_quantities(q(30_000, "tonne")) == {"N": q(13_800, "tonne")}
    assert urea.price_adjustment(ind.NutrientAnalysis(N=D("45.5")), unit_price=400) == D(400) * D("-.5") / 46
    loading = DeliveryWindow("S19-LOAD", at(2027, 3, 10), at(2027, 3, 20), WindowKind.LOADING)
    vessel = cargo_obligation(CargoTerms("S19-CARGO", "S19", delivery_month(2027, 3), loading, q(30_000, "tonne"),
                                         "SYNTHETIC.LOAD-PORT",
                                         tolerance=QuantityToleranceRule.symmetric_percentage(D("0.10"))))
    assert vessel.quantity == q(30_000, "tonne")
    assert balance(resolve_forward(urea, ctx(2027, 2, 1), inputs(payment_date=date(2027, 4, 1)))) == -12_000_000


# =========================================================================== environmental

EUA = env.EligibilityCriteria(programme_id="SYNTHETIC.ETS", registry_id="SYNTHETIC.REGISTRY",
                              compliance_periods=("2027",), accepted_verification=())


def test_s20_carbon_allowance_future_registry_transfer() -> None:
    allowance = ForwardFactory.carbon_allowance(
        direction="buy", criteria=EUA, scheme="SYNTHETIC ETS", phase="4",
        retirement=env.RetirementInstruction(kind="surrender", compliance_period="2027", deadline=date(2028, 9, 30)),
        **common("S20", (10_000, "tCO2e"), p.fixed_price(80, currency="EUR", quotation_unit="EUR/tCO2e"),
                 date(2027, 12, 1), date(2027, 12, 15)))
    result = resolve_forward(allowance, ctx(2027, 11, 1), inputs(payment_date=date(2027, 12, 20)))
    assert balance(result) == -800_000 and result.obligations[0].quantity.quantity == 10_000
    registry = RegistryTerms("SYNTHETIC.REGISTRY", "ACC-SELLER", "ACC-BUYER", frozenset({"EUA"}), frozenset({2027}))
    window = DeliveryWindow("S20-W", at(2027, 12, 1), at(2027, 12, 16))
    pending = ForwardDelivery.open(registry_obligation("S20-REG", "S20", q(10_000, "tCO2e"), window, registry))
    moved = record_registry_transfer(pending, registry, RegistryUnits("EUA", 2027, "ACC-SELLER", "ACC-BUYER"),
                                     delivery_id="TX-1", transfer_reference="SYNTHETIC.TX-1",
                                     quantity=q(10_000, "tCO2e"), transferred_at=at(2027, 12, 3),
                                     source_id="SYNTHETIC.REGISTRY")
    assert moved.delivered == q(10_000, "tCO2e")
    with pytest.raises(ForwardValidationError, match="vintage"):
        record_registry_transfer(pending, registry, RegistryUnits("EUA", 2019, "ACC-SELLER", "ACC-BUYER"),
                                 delivery_id="TX-2", transfer_reference="SYNTHETIC.TX-2",
                                 quantity=q(10_000, "tCO2e"), transferred_at=at(2027, 12, 3),
                                 source_id="SYNTHETIC.REGISTRY")


OFFSETS = env.EligibilityCriteria(programme_id="SYNTHETIC.VCS", registry_id="SYNTHETIC.VREG",
                                  vintages=env.VintageRange(2025, 2027), projects=("P1",))


def test_s21_future_issued_carbon_credit_conditional_issuance_and_transfer() -> None:
    contract = ForwardFactory.deliverable(direction="buy", commodity="VCU", **common(
        "S21", (50_000, "tCO2e"), p.fixed_price(20, currency="USD", quotation_unit="USD/tCO2e"),
        date(2027, 1, 1), date(2027, 12, 31)))
    offsets = env.CarbonOffsetForward(contract=contract, criteria=OFFSETS, source="future_issuance",
                                      expected_issuance_start=date(2027, 1, 1), expected_issuance_end=date(2027, 6, 30))
    forecast = env.ExpectedIssuance(record_id="F1", quantity=q(50_000, "tCO2e"), expected_on=date(2027, 4, 1),
                                    source="SYNTHETIC.DEVELOPER")
    before = env.environmental_position(offsets, as_of=date(2027, 3, 1), expected=[forecast])
    assert before.status is env.DeliveryStatus.AWAITING_ISSUANCE and before.deliverable_now == q(0, "tCO2e")
    batch = env.CertificateBatch(batch_id="B1", programme_id="SYNTHETIC.VCS", registry_id="SYNTHETIC.VREG",
                                 quantity=q(30_000, "tCO2e"), vintage=2026, project_id="P1", verification="verified",
                                 issued_on=date(2027, 4, 1))
    unconfirmed = env.IssuanceRecord(record_id="I0", batch=batch, reported_on=date(2027, 4, 2), confirmed=False,
                                     source="registry")
    assert env.environmental_position(offsets, as_of=date(2027, 4, 10), expected=[forecast],
                                      issuances=[unconfirmed]).deliverable_now == q(0, "tCO2e")
    issued = env.IssuanceRecord(record_id="I1", batch=batch, reported_on=date(2027, 4, 2), confirmed=True,
                                source="registry")
    moved = env.environmental_position(offsets, as_of=date(2027, 5, 10), expected=[forecast], issuances=[issued],
                                       transfers=[env.TransferRecord(record_id="T1", batch=batch,
                                                                     quantity=q(20_000, "tCO2e"),
                                                                     transferred_on=date(2027, 5, 1),
                                                                     registry_reference="SYNTHETIC.TX-T1")])
    assert moved.status is env.DeliveryStatus.PARTIALLY_TRANSFERRED
    assert (moved.committed, moved.confirmed_issuance, moved.delivered, moved.outstanding) == (
        q(50_000, "tCO2e"), q(30_000, "tCO2e"), q(20_000, "tCO2e"), q(30_000, "tCO2e"))
    assert balance(resolve_forward(offsets, ctx(2027, 1, 2), inputs(payment_date=date(2028, 1, 10)))) == -1_000_000


def test_s22_renewable_certificate_vintage_and_verification() -> None:
    criteria = env.EligibilityCriteria(programme_id="SYNTHETIC.REC", registry_id="SYNTHETIC.REC-REG",
                                       vintages=env.VintageRange(2027, 2027))
    certificates = env.RenewableCertificateForward(
        contract=ForwardFactory.deliverable(direction="buy", commodity="REC", **common(
            "S22", (1000, "MWh"), p.fixed_price(3, **EUR_MWH), date(2027, 1, 1), date(2027, 12, 31))),
        criteria=criteria, certificate_kind="rec", technologies=("wind",), production_start=date(2027, 1, 1),
        production_end=date(2027, 12, 31))

    def batch(vintage, verification):
        return env.CertificateBatch(batch_id=f"R{vintage}", programme_id="SYNTHETIC.REC",
                                    registry_id="SYNTHETIC.REC-REG", quantity=q(500, "MWh"), vintage=vintage,
                                    project_id="WF-1", verification=verification, issued_on=date(2027, 6, 1),
                                    produced_from=date(2027, 3, 1), produced_to=date(2027, 3, 31),
                                    attributes={"technology": "wind"})

    assert certificates.eligible(batch(2027, "verified"))
    assert len(certificates.batch_problems(batch(2025, None))) == 2  # vintage and verification
    assert certificates.certificates_for(q(D("1234.7"), "MWh")) == q(1234, "MWh")
    assert balance(resolve_forward(certificates, ctx(2027, 1, 2), inputs(payment_date=date(2028, 1, 31)))) == -3_000


# =========================================================================== freight and currency


def test_s23_forward_freight_agreement_route_average_rate() -> None:
    cape = fr.VesselClass(class_id="Capesize", minimum_dwt=150000)
    route = fr.FreightRoute(route_id="SYNTHETIC.C5", vessel_class=cape, basis="voyage", index_id="SYNTHETIC.C5-IDX",
                            cargo_size=q(170_000, "tonne"))
    ffa = fr.freight_forward("S23", route, 2027, 3, quantity=170_000, contract_rate=D("9.50"), currency="USD",
                             direction="buy", trade_date=TRADE,
                             dates=(date(2027, 3, 10), date(2027, 3, 20), date(2027, 3, 30)))
    records = tuple(observed(f, v, unit="USD/tonne") for f, v in zip(ffa.reference_fixings(), (9, 10, 11),
                                                                      strict=True))
    partial = resolve_forward(ffa, ctx(2027, 4, 5), inputs(payment_date=date(2027, 4, 9), observations=records[:2]))
    assert balance(partial) is None  # the month's average is not final yet
    result = resolve_forward(ffa, ctx(2027, 4, 5), inputs(payment_date=date(2027, 4, 9), observations=records))
    assert result.pricing.settlement_price == 10 and balance(result) == 85_000  # 170,000 t x (10.00 - 9.50)
    assert ffa.settlement_amount(10).amount == 85_000


def test_s24_multi_currency_forward_contractual_fx_conversion() -> None:
    final = fixing("BRENT", date(2027, 3, 2))
    definition = ForwardFactory.create(settlement="non_deliverable", settlement_currency="EUR", commodity="OIL",
                                       **common("S24", (10_000, "bbl"), p.fixed_price(70, **USD_BBL),
                                                maturity=date(2027, 3, 6)))
    ndf = c.non_deliverable(definition, reference=final, direction="buy", fx_methodology="reference")
    terms = s.CurrencyConversionTerms(quotation_currency="USD", contract_currency="USD", settlement_currency="EUR",
                                      method="floating", rate_base="EUR", rate_quote="USD", fixing_offset_days=-2,
                                      fixing_source="SYNTHETIC.FX")
    rate = FXFixing(base="EUR", quote="USD", rate=D("1.25"), source="SYNTHETIC.FX",
                    timestamp=datetime(2027, 3, 6, tzinfo=UTC), tenor="spot", methodology="reference")
    arguments = {"terms": terms, "settlement_id": "S24", "payment_date": date(2027, 3, 8), "buyer": BUYER,
                 "seller": SELLER, "observations": [observed(final, 78, unit="USD/bbl")]}
    waiting = s.settle_non_deliverable(ndf, ctx(2027, 3, 4), **arguments)
    assert waiting.amount is None and waiting.outstanding  # the FX fixing is not yet known
    settled = s.settle_non_deliverable(ndf, ctx(2027, 3, 10), fx_fixing=rate, **arguments)
    assert settled.original == Money(amount=80_000, currency="USD")  # Q (S - K) in the quotation currency
    assert settled.amount == Money(amount=64_000, currency="EUR")  # divided by 1.25 USD per EUR
    assert settled.conversion.operation == "divide" and settled.cashflows[0].currency == "EUR"


# =========================================================================== structures and lifecycle

MERCHANT = PartyReference(party_id="SYNTHETIC.MERCHANT", role="merchant")
MINE = PartyReference(party_id="SYNTHETIC.MINE", role="supplier")
MILL = PartyReference(party_id="SYNTHETIC.MILL", role="customer")


def ore_leg(iid, direction, price, buyer, seller, start, end, credit):
    contract = ForwardFactory.deliverable(direction=direction, commodity="ORE", **common(
        iid, (10_000, "t"), p.fixed_price(price, currency="USD", quotation_unit="USD/t"), start, end))
    return st.StructureLeg(leg_id=iid, contract=contract, buyer=buyer, seller=seller, credit_reference=credit)


def test_s25_back_to_back_forwards_independent_linked_obligations() -> None:
    purchase = ore_leg("BUY", "buy", 200, MERCHANT, MINE, date(2027, 3, 1), date(2027, 3, 31), "SYNTHETIC.LC-1")
    sale = ore_leg("SELL", "sell", 210, MILL, MERCHANT, date(2027, 4, 1), date(2027, 4, 30), "OPEN-ACCOUNT")
    structure = st.back_to_back("S25", purchase, sale, link_reference="SYNTHETIC.FILE-14")
    assert st.contracted_margin(structure).amount == Money(amount=100_000, currency="USD")
    assert {"counterparty", "delivery_period", "credit_arrangement", "netting"} <= set(st.differences(structure))
    resolved = resolve_forward(structure, ctx(2027, 2, 1), inputs(payment_date=date(2027, 5, 10)))
    buy, sell = resolved.legs
    assert (balance(buy), balance(sell)) == (-2_000_000, 2_100_000)
    assert buy.cashflows.items[0].receiver == MINE and sell.cashflows.items[0].payer == MILL
    assert len(resolved.obligations) == 4  # nothing is netted between the two contracts


def test_s26_partially_terminated_forward_amendment_and_outstanding_exposure() -> None:
    ledger = QuantityLedger("S26", {"2027-03": q(5000, "bbl"), "2027-04": q(5000, "bbl")})
    termination = lc.PartialTermination(termination_id="PT1", instrument_id="S26", period="2027-04",
                                        quantity=q(2000, "bbl"), effective_at=at(2027, 3, 15),
                                        recorded_at=at(2027, 3, 15), reason="reduced requirement")
    result = lc.partially_terminate(termination, ledger=ledger, settled_periods=("2027-03",))
    assert result.ledger.contracted("2027-04") == q(3000, "bbl")
    assert result.ledger.original("2027-04") == q(5000, "bbl")  # the original commitment stays readable
    with pytest.raises(ForwardValidationError, match="already settled"):
        lc.partially_terminate(replace(termination, period="2027-03"), settled_periods=("2027-03",))
    amended = ForwardFactory.deliverable(direction="buy", commodity="OIL", **common(
        "S26", (8000, "bbl"), p.fixed_price(70, **USD_BBL), date(2027, 3, 1), date(2027, 4, 30), version=2))
    (outstanding,) = ex.outstanding_exposures(amended, delivered=q(5000, "bbl"))
    assert outstanding.quantity == q(3000, "bbl")
    assert balance(resolve_forward(amended, ctx(2027, 3, 16), inputs(payment_date=date(2027, 5, 10)))) == -560_000


def test_s27_quantity_flexible_gas_forward_period_and_cumulative_limits() -> None:
    swing = VolumeFlexibility("S27-SWING", "BUYER", "MWh", (
        VolumeLimit("hourly", maximum=q(10, "MWh")),
        VolumeLimit("daily", minimum=q(100, "MWh"), maximum=q(200, "MWh")),
        VolumeLimit("monthly", maximum=q(250, "MWh"))), capacity=q(10, "MWh"))

    def hours(start):
        return [TimeInterval(start + timedelta(hours=i), start + timedelta(hours=i + 1)) for i in range(24)]

    day1, day2 = hours(at(2027, 1, 4)), hours(at(2027, 1, 5))
    elections = [VolumeElection(f"E{i}", "BUYER", at(2027, 1, 1), hour, q(5, "MWh")) for i, hour in enumerate(day2)]
    outcome = resolve_volume_elections(swing, elections, as_of=at(2027, 1, 2), base={h: q(6, "MWh") for h in day1},
                                       intervals=day1 + day2)
    # Each day stays inside its band, but the month would pass 250 MWh: the last three hours are refused.
    assert len(outcome.rejected) == 3 and "monthly" in outcome.rejected[0][1]
    contract = c.flexible(ForwardFactory.deliverable(direction="buy", commodity="NG", **common(
        "S27", (250, "MWh"), p.fixed_price(30, **EUR_MWH), date(2027, 1, 1), date(2027, 1, 31))),
        quantity_range=(200, 250))
    open_quantity = resolve_forward(contract, ctx(2027, 1, 2), inputs(payment_date=date(2027, 2, 20)))
    assert open_quantity.flexibility.outstanding == ("quantity",)
    elected = resolve_forward(contract, ctx(2027, 1, 2), inputs(payment_date=date(2027, 2, 20), quantity=244))
    assert elected.quantities.elected == 244 and balance(elected) == -7_320  # 144 + 21 x 5 - 5 accepted MWh
    with pytest.raises(ForwardValidationError):
        resolve_forward(contract, ctx(2027, 1, 2), inputs(payment_date=date(2027, 2, 20), quantity=264))


def test_s28_provisionally_priced_forward_invoice_and_true_up() -> None:
    final_fix = fixing("FINAL", date(2027, 3, 10))
    contract = ForwardFactory.deliverable(direction="buy", commodity="OIL", **common(
        "S28", (10_000, "bbl"), p.provisional_price(70, final_terms=p.indexed_price(final_fix, **USD_BBL)),
        date(2027, 3, 1), date(2027, 3, 6)))
    sides = {"buyer": BUYER, "seller": SELLER}
    provisional = s.provisional_settlement(contract, ctx(2027, 3, 1), settlement_id="S28-PROV",
                                           payment_date=date(2027, 3, 8), percentage=D("0.9"), **sides)
    assert provisional.amount.amount == -630_000 and not provisional.is_final  # 90% of 10,000 x 70
    still_open = s.finalise_settlement(provisional, contract, ctx(2027, 3, 5), adjustment_id="S28-TRUE-UP",
                                       payment_date=date(2027, 3, 20))
    assert not still_open.is_resolved
    done = s.finalise_settlement(provisional, contract, ctx(2027, 3, 15), adjustment_id="S28-TRUE-UP",
                                 payment_date=date(2027, 3, 20), observations=[observed(final_fix, 80, unit="USD/bbl")])
    assert done.final_amount.amount == -800_000 and done.adjustment.amount.amount == -170_000
    history = s.SettlementHistory((provisional, done.adjustment))
    assert history.amount_in_force("S28-PROV").amount == -800_000 and history.is_final("S28-PROV")


def example(folder, kind):
    path = files("commodex.instruments.forwards").joinpath("reference_data", "examples", folder, f"{kind}.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_s29_cleared_forward_external_clearing_and_collateral() -> None:
    records = [example("cash_settled", kind) for kind in ("forward_contract", "clearing_record")]
    provider = ForwardRecordProvider(records)
    context = ctx(2027, 5, 2)
    contract = adapt_record(records[0]).value
    clearing = provider.get_clearing_record("SYN-OIL-CASH", context=context)
    assert clearing.arrangement == "centrally_cleared" and clearing.clearing_house_id == "SYNTHETIC.CCP"
    margin = s.VariationMarginRequirement(requirement_id="S29-VM", agreement_id=clearing.agreement_id, currency="USD",
                                          signed_for_party_a=-12_000, determination_date=date(2027, 4, 15),
                                          source="SYNTHETIC.CCP")
    moved = s.variation_margin_transfer(clearing, margin, instrument_id="SYN-OIL-CASH", payment_date=date(2027, 4, 16))
    assert moved.cashflow.payer == clearing.party_a and moved.cashflow.amount.value == 12_000
    (final,) = get_fixings(contract.settlement_reference)
    settled = resolve_forward(contract, context, ResolutionInputs(
        buyer=clearing.party_a, seller=clearing.party_b, payment_date=date(2027, 5, 5),
        observations=(observed(final, "77.50", unit="USD/bbl"),)))
    assert balance(settled) == 10_000  # 5,000 bbl x (77.50 - 75.50), settled with the clearing house


def test_s30_forward_strip_amendment_parent_child_versions() -> None:
    quarter = ForwardFactory.strip(strip_id="S30", periods=[(date(2027, 4, 1), date(2027, 4, 30)),
                                                            (date(2027, 5, 1), date(2027, 5, 31)),
                                                            (date(2027, 6, 1), date(2027, 6, 30))],
                                   trade_date=TRADE, commodity="OIL", specification="SYNTHETIC.S30.SPEC",
                                   quantity=(10_000, "bbl"), pricing=p.fixed_price(70, **USD_BBL))
    structure = st.strip_from_definitions(quarter, direction="buy", buyer=BUYER, seller=SELLER)
    may = structure.leg("S30-20270501")
    child = may.contract.instrument
    amended = c.deliverable(replace(child, version=2, quantity_terms=replace(child.quantity_terms, quantity=12_000)),
                            direction="buy")
    revised = structure.replace_leg("S30-20270501", amended, change="May volume increased")
    assert (structure.revision, revised.revision) == (1, 2)
    assert revised.leg_versions()["S30-20270501"] == ("1", "2")
    assert revised.history()[0].leg("S30-20270501").quantity.magnitude == 10_000
    before = resolve_forward(structure, ctx(2027, 3, 1), inputs(payment_date=date(2027, 7, 10)))
    after = resolve_forward(revised, ctx(2027, 3, 1), inputs(payment_date=date(2027, 7, 10)))
    assert [balance(leg) for leg in before.legs] == [-700_000, -700_000, -700_000]
    assert [balance(leg) for leg in after.legs] == [-700_000, -840_000, -700_000]
    may_delivery = next(o for o in after.obligations if o.obligation_id.startswith("S30-20270501"))
    assert may_delivery.obligation_id == "S30-20270501:2:delivery"  # the amended version
    assert may_delivery.quantity.quantity == 12_000

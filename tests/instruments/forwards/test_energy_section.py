"""Section 14: energy forwards."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import ClassVar

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.physical import gas_days as gas
from commodex.core.calendar.physical.power_delivery import (
    create_power_convention,
    load_product,
)
from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.quantity.tolerances import QuantityToleranceRule
from commodex.instruments.base.references import GradeReference
from commodex.instruments.cashflows.money import Money
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSettlementTerms,
    ForwardValidationError,
    SpecificationReference,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import energy as e
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.delivery import (
    CargoTerms,
    DeliveryWindow,
    DestinationRestriction,
    DestinationRight,
    WindowKind,
    delivery_month,
)
from commodex.instruments.forwards.exceptions import MissingForwardInputError
from commodex.instruments.forwards.flexibility import (
    VolumeFlexibility,
    VolumeLevel,
    VolumeLimit,
)
from commodex.instruments.forwards.quantities import (
    FlowRate,
    MeterReading,
    QuantityAmount,
)
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)
from commodex.instruments.spot.pricing import location_adjustment
from commodex.instruments.spot.quantities import CalorificBasis

TRADE = date(2026, 11, 2)
NOW = datetime(2027, 3, 1, tzinfo=UTC)
CTX = ForwardContext(as_of=NOW)
KNOWN = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
PERIOD_CONTEXT = PricingPeriodContext(KNOWN, KNOWN, strict=False)
META = {"published_at": KNOWN, "recorded_at": KNOWN, "effective_from": date(2026, 1, 1)}
DAY = timedelta(days=1)


def at(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def q(value, unit) -> QuantityAmount:
    return QuantityAmount(value, unit)


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


def observation(fix, price, *, unit, currency="USD"):
    return Observation(observation_id=fix.name, observable_reference=fix.reference, observation_key=fix.key,
                       value=ObservationValue(value_type="decimal", value=Decimal(price), unit=unit,
                                              currency=currency),
                       published_at=NOW - DAY, status="final")


def instrument(instrument_id="F", *, commodity="CRUDE", quantity=650_000, unit="bbl", price=None,
               quote="USD/bbl", method="physical", start=date(2027, 4, 1), end=date(2027, 4, 30), grade=None):
    price = price or p.fixed_price(75, currency=quote.split("/")[0], quotation_unit=quote)
    return ForwardInstrument(
        instrument_id=instrument_id, commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id=f"{commodity}-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=price,
        delivery_terms=ForwardDeliveryTerms(delivery_start=start, delivery_end=end,
                                            grade_reference=GradeReference(grade_id=grade) if grade else None),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=price.currency),
        maturity_date=end,
    )


def physical(**terms):
    return c.deliverable(instrument(**terms), direction="buy")


def cash(**terms):
    definition = instrument(method="cash", **terms)
    reference = p.indexed_price(fixing("REF", date(2027, 4, 30)), currency="USD",
                                quotation_unit=definition.pricing_terms.quotation_unit)
    return c.cash_settled(definition, reference=reference, direction="buy")


def cargo(instrument_id="F", quantity=None, **extra):
    loading = DeliveryWindow("LOAD", at(2027, 4, 10), at(2027, 4, 20), WindowKind.LOADING)
    base = {"tolerance": QuantityToleranceRule.symmetric_percentage(Decimal("0.05")),
            "destinations": DestinationRestriction(prohibited=frozenset({"EMBARGOED"})),
            "destination_rights": (DestinationRight("BUYER", frozenset({"FOS", "ZEEBRUGGE"}), timedelta(days=5)),)}
    base.update(extra)
    return CargoTerms("CARGO-1", instrument_id, delivery_month(2027, 4), loading, quantity or q(650_000, "bbl"),
                      "LOAD-TERM", **base)


class WeekdayCalendar:
    """Stand-in business-day calendar: weekdays except listed holidays."""

    def __init__(self, *holidays):
        self.holidays = set(holidays)

    def is_business_day(self, day):
        return day.weekday() < 5 and day not in self.holidays


# --------------------------------------------------------------------------- shared terms


class TestSharedTerms:
    def test_pricing_window_dates_and_timing(self) -> None:
        window = e.PricingWindow(anchor="bill_of_lading", before=2, after=2, calendar=WeekdayCalendar(date(2027, 4, 9)))
        # B/L Thursday 8 April; Friday 9 April is a holiday, so the after-days skip to Monday and Tuesday.
        assert window.dates(date(2027, 4, 8)) == (date(2027, 4, 6), date(2027, 4, 7), date(2027, 4, 8),
                                                  date(2027, 4, 12), date(2027, 4, 13))
        assert window.timing(date(2027, 3, 1), date(2027, 4, 1), date(2027, 4, 30)) == "before_delivery"
        assert window.timing(date(2027, 4, 15), date(2027, 4, 1), date(2027, 4, 30)) == "during_delivery"
        assert window.timing(date(2027, 4, 30), date(2027, 4, 1), date(2027, 4, 30)) == "spanning_delivery"
        assert window.timing(date(2027, 5, 10), date(2027, 4, 1), date(2027, 4, 30)) == "after_delivery"

    def test_benchmarks_need_no_vendor_but_futures_need_a_roll_rule(self) -> None:
        dated = e.EnergyBenchmark(benchmark_id="DATED", kind="physical_assessment",
                                  reference=ObservableReference(observable_id="DATED"))
        assert dated.provider is None and dated.fixing(date(2027, 4, 1)).name == "DATED@2027-04-01"
        with pytest.raises(ForwardValidationError, match="contract-month rule"):
            e.EnergyBenchmark(benchmark_id="FUT", kind="futures_derived",
                              reference=ObservableReference(observable_id="FUT"))

    def test_quality_check_reports_missing_values_as_missing(self) -> None:
        limits = (e.QualityLimit(attribute_id="sulphur", unit="mg/kg", maximum=10),
                  e.QualityLimit(attribute_id="density", unit="kg/m^3", minimum=820, maximum=845))
        partial = e.check_quality(limits, {"sulphur": 8})
        assert partial.conforms is None and partial.missing == ("density",)
        failed = e.check_quality(limits, {"sulphur": 12, "density": 830})
        assert failed.conforms is False and "sulphur" in failed.breaches

    def test_energy_content_from_a_heating_value(self) -> None:
        hv = e.HeatingValue(measurement_reference="GC-1", value=Decimal("0.0396"), energy_unit="GJ",
                            per_unit="m^3", basis=CalorificBasis.GCV_HHV)
        assert e.energy_of(q(1_000_000, "m^3"), hv) == q(39_600, "GJ")
        conversion = e.energy_conversion(hv)
        assert (conversion.from_unit, conversion.to_unit, conversion.factor) == ("m^3", "GJ", Decimal("0.0396"))


class TestIndexation:
    QUOTE: ClassVar[dict[str, str]] = {"currency": "USD", "quotation_unit": "USD/MMBtu"}
    OIL = (fixing("BRENT-1", date(2027, 1, 5)), fixing("BRENT-2", date(2027, 1, 6)))
    HUB = fixing("HUB", date(2027, 1, 7))
    RECORDS = (observation(OIL[0], 80, unit="USD/bbl"), observation(OIL[1], 90, unit="USD/bbl"),
               observation(HUB, 10, unit="USD/MMBtu"))

    def resolve(self, terms):
        return p.resolve_forward_price(terms, context=CTX, observations=self.RECORDS).unit_price

    def test_oil_indexed_and_hybrid_prices_resolve_exactly(self) -> None:
        oil = e.oil_indexed_price(self.OIL, slope="0.14", constant="0.5", indexation_reference="SPA clause 7.2",
                                  **self.QUOTE)
        assert self.resolve(oil) == Decimal("12.40")  # 0.14 x 85 + 0.5
        hybrid = e.hybrid_price([("oil", oil, "0.6"), ("hub", p.indexed_price(self.HUB, **self.QUOTE), "0.4")],
                                **self.QUOTE)
        assert self.resolve(hybrid) == Decimal("11.44")
        with pytest.raises(ForwardValidationError, match="sum to one"):
            e.hybrid_price([("oil", oil, "0.6"), ("hub", p.indexed_price(self.HUB, **self.QUOTE), "0.3")],
                           **self.QUOTE)

    def test_foreign_currency_oil_needs_an_fx_methodology(self) -> None:
        with pytest.raises(ForwardValidationError, match="FX methodology"):
            e.oil_indexed_price(self.OIL, slope="0.14", indexation_reference="x", oil_currency="USD",
                                currency="EUR", quotation_unit="EUR/MWh")

    def test_indexation_windows(self) -> None:
        assert e.IndexationWindow(6, 0, 1).months(2027, 7) == tuple((2027, m) for m in range(1, 7))
        assert e.IndexationWindow(9, 0, 3).months(2027, 2)[-1] == (2026, 12)  # set in January for Jan-Mar
        assert e.IndexationWindow(3, 1, 1).months(2027, 1) == ((2026, 9), (2026, 10), (2026, 11))


# --------------------------------------------------------------------------- 14.1 crude oil


class TestCrudeOil:
    def test_cargo_forward_with_loading_month_tolerance_and_destinations(self) -> None:
        crude = e.CrudeOilForward(contract=physical(), form="cargo", cargo=cargo(),
                                  pricing_window=e.PricingWindow(anchor="bill_of_lading", before=2, after=2))
        assert crude.loading_month == delivery_month(2027, 4)
        assert not crude.check_quantity(q(610_000, "bbl")).within  # below 95%
        assert crude.check_quantity(q(640_000, "bbl")).within
        assert crude.destination_violation("EMBARGOED")
        assert crude.pricing_timing(date(2027, 4, 15)) == "during_delivery"

    def test_delivery_forms_are_consistent_with_settlement(self) -> None:
        assert e.CrudeOilForward(contract=cash(), form="cash_settled").financial
        with pytest.raises(ForwardValidationError, match="settle financially"):
            e.CrudeOilForward(contract=physical(), form="cash_settled")
        with pytest.raises(ForwardValidationError, match="only applies to a physically"):
            e.CrudeOilForward(contract=cash(), form="pipeline", pipeline="P", delivery_point="X")
        with pytest.raises(ForwardValidationError, match="pipeline and delivery point"):
            e.CrudeOilForward(contract=physical(), form="pipeline", pipeline="CAPLINE")
        tank = e.CrudeOilForward(contract=physical(), form="tank_transfer", terminal="TANK-FARM-7",
                                 tolerance=QuantityToleranceRule.symmetric_percentage(Decimal("0.01")))
        assert tank.check_quantity(q(650_000, "bbl")).within

    def test_benchmark_linked_prices_must_observe_declared_benchmarks(self) -> None:
        declared = e.EnergyBenchmark(benchmark_id="DATED", kind="physical_assessment",
                                     reference=ObservableReference(observable_id="DATED"))
        futures = e.EnergyBenchmark(benchmark_id="FRONT", kind="futures_derived", contract_month_rule="front month",
                                    reference=ObservableReference(observable_id="FRONT"))
        priced = p.differential_price(declared.fixing(date(2027, 4, 15)), Decimal("-1.25"),
                                      currency="USD", quotation_unit="USD/bbl")
        crude = e.CrudeOilForward(contract=physical(price=priced), form="cargo", cargo=cargo(),
                                  benchmarks=(declared, futures))
        assert crude.benchmark_linked and crude.futures_derived
        with pytest.raises(ForwardValidationError, match="declared benchmark"):
            e.CrudeOilForward(contract=physical(price=priced), form="cargo", cargo=cargo(), benchmarks=(futures,))


# --------------------------------------------------------------------------- 14.2 refined products


class TestRefinedProducts:
    SUMMER = e.SeasonalSpecification(label="summer", specification_id="GASOLINE-RVP-60", start=(4, 15),
                                     end=(10, 1), limits=(e.QualityLimit(attribute_id="rvp", unit="kPa", maximum=60),))
    WINTER = e.SeasonalSpecification(label="winter", specification_id="GASOLINE-RVP-90", start=(10, 1),
                                     end=(4, 15), limits=(e.QualityLimit(attribute_id="rvp", unit="kPa", maximum=90),))

    def forward(self, **terms):
        base = {"contract": physical(commodity="GASOLINE", quantity=30_000, unit="t", quote="USD/t"),
                "product": "gasoline", "seasonal_specifications": (self.SUMMER, self.WINTER),
                "quality_limits": (e.sulphur_limit(10), e.density_range(720, 775)),
                "regional_grades": (e.RegionalGrade(region="NWE", grade=GradeReference(grade_id="EBOB"),
                                                    specification_id="EN228",
                                                    limits=(e.QualityLimit(attribute_id="ron", unit="1",
                                                                           minimum=95),)),),
                "delivery_region": "NWE"}
        base.update(terms)
        return e.RefinedProductForward(**base)

    def test_seasonal_and_regional_specifications_apply_by_date(self) -> None:
        product = self.forward()
        assert product.specification_on(date(2027, 4, 10)).label == "winter"
        assert product.specification_on(date(2027, 4, 20)).label == "summer"
        ok = {"sulphur": 8, "density": 740, "rvp": 75, "ron": 95}
        assert product.check_quality(date(2027, 4, 10), ok).conforms is True
        summer = product.check_quality(date(2027, 4, 20), ok)
        assert summer.conforms is False and "rvp" in summer.breaches

    def test_seasons_must_cover_delivery_and_mass_products_price_per_tonne(self) -> None:
        with pytest.raises(ForwardValidationError, match="No seasonal specification covers"):
            self.forward(seasonal_specifications=(self.SUMMER,))
        with pytest.raises(ForwardValidationError, match="price per kg"):
            e.RefinedProductForward(contract=physical(commodity="COKE"), product="petroleum_coke")
        with pytest.raises(ForwardValidationError, match="No grade is agreed"):
            self.forward(delivery_region="USGC")

    def test_location_premiums_and_batch_sizes(self) -> None:
        index = fixing("EBOB", date(2027, 4, 20))
        priced = p.indexed_price(index, currency="USD", quotation_unit="USD/t")
        product = self.forward(contract=physical(commodity="GASOLINE", quantity=30_000, unit="t", price=priced),
                               location_adjustments=(location_adjustment(Decimal("4.50"), "barge FOB ARA premium"),),
                               batch_size=e.BatchSize(minimum=q(1_000, "t"), maximum=q(5_000, "t"),
                                                      increment=q(500, "t")))
        price = p.resolve_forward_price(product.priced_terms(), context=CTX,
                                        observations=(observation(index, 800, unit="USD/t"),))
        assert price.unit_price == Decimal("804.50")
        problems = product.check_batches([q(2_500, "t"), q(750, "t"), q(1_200, "t")])
        assert set(problems) == {1, 2}


# --------------------------------------------------------------------------- 14.3 natural gas


@pytest.fixture
def eu_gas():
    return gas.european_gas_convention(**META)


def gas_contract(*, method="physical", quote="EUR/MWh", **terms):
    definition = ForwardInstrument(
        instrument_id="GAS", commodity=CommodityReference(commodity_id="NG"),
        specification=SpecificationReference(specification_id="NG-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=7450, unit="MWh"),
        pricing_terms=(price := terms.pop("price", None) or p.fixed_price(30, currency="EUR", quotation_unit=quote)),
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 10, 1), delivery_end=date(2027, 10, 31)),
        settlement_terms=ForwardSettlementTerms(settlement_method=method, settlement_currency=price.currency),
        maturity_date=date(2027, 11, 30),
    )
    if method == "physical":
        return c.deliverable(definition, direction="buy")
    reference = p.indexed_price(fixing("TTF", date(2027, 10, 31)), currency=price.currency, quotation_unit=quote)
    return c.cash_settled(definition, reference=reference, direction="buy")


HUB = e.GasDeliveryPoint(hub="TTF")


class TestNaturalGas:
    def test_monthly_flow_uses_elapsed_gas_days(self, eu_gas) -> None:
        month = e.NaturalGasForward(contract=gas_contract(), tenor=e.GasTenor(kind="month", year=2027, month=10),
                                    convention=eu_gas, delivery_point=HUB, flow_rate=FlowRate(10, "MW"))
        days = month.gas_days(PERIOD_CONTEXT)
        assert len(days) == 31 and days[0][1].start.value.hour == 4  # 06:00 Brussels summer time
        hours = {label: (interval.end.value - interval.start.value) / timedelta(hours=1) for label, interval in days}
        assert hours[date(2027, 10, 30)] == 25  # clocks go back during this gas day
        assert month.scheduled_quantity(PERIOD_CONTEXT) == q(7_450, "MWh")
        ledger = month.delivery_ledger("OBL-1", PERIOD_CONTEXT)
        assert len(ledger.requirements) == 31 and ledger.requirements[0].location == "TTF"

    def test_tenor_kinds(self, eu_gas) -> None:
        def days(tenor):
            forward = e.NaturalGasForward(contract=gas_contract(), tenor=tenor, convention=eu_gas, delivery_point=HUB,
                                          daily_quantity=q(240, "MWh"))
            return forward.gas_days(PERIOD_CONTEXT)

        assert len(days(e.GasTenor(kind="balance_of_month", day=date(2027, 10, 20)))) == 12
        assert len(days(e.GasTenor(kind="weekend", day=date(2027, 10, 23)))) == 2
        assert len(days(e.GasTenor(kind="quarter", year=2027, quarter=4))) == 92
        assert len(days(e.GasTenor(kind="custom_strip", day=date(2027, 10, 5), end=date(2027, 10, 8)))) == 3
        with pytest.raises(ForwardValidationError, match="Saturday"):
            e.GasTenor(kind="weekend", day=date(2027, 10, 22))
        with pytest.raises(ForwardValidationError, match="exactly"):
            e.GasTenor(kind="month", year=2027)

    def test_supply_terms_are_validated(self, eu_gas) -> None:
        tenor = e.GasTenor(kind="month", year=2027, month=10)
        common = {"tenor": tenor, "convention": eu_gas, "delivery_point": HUB}
        with pytest.raises(ForwardValidationError, match="interruption rule"):
            e.NaturalGasForward(contract=gas_contract(), firmness="interruptible", daily_quantity=q(240, "MWh"),
                                **common)
        with pytest.raises(ForwardValidationError, match="volume flexibility"):
            e.NaturalGasForward(contract=gas_contract(), **common)
        swing = VolumeFlexibility(right_id="SWING", holder="BUYER", unit="MWh", limits=(
            VolumeLimit(level=VolumeLevel.DAILY, minimum=q(0, "MWh"), maximum=q(480, "MWh")),))
        variable = e.NaturalGasForward(contract=gas_contract(), volume_flexibility=swing, **common)
        with pytest.raises(ForwardValidationError, match="follows nominations"):
            variable.scheduled_quantity(PERIOD_CONTEXT)
        with pytest.raises(ForwardValidationError, match="physical gas only"):
            e.NaturalGasForward(contract=gas_contract(method="cash"), tenor=tenor, convention=eu_gas,
                                daily_quantity=q(240, "MWh"), renominations_permitted=True)
        with pytest.raises(ForwardValidationError, match="exit"):
            e.GasDeliveryPoint(pipeline="NEL")

    def test_calorific_value_and_transport_adjustments(self, eu_gas) -> None:
        hv = e.HeatingValue(measurement_reference="GC-OCT", value=Decimal("0.011"), energy_unit="MWh",
                            per_unit="m^3", basis=CalorificBasis.GCV_HHV)
        forward = e.NaturalGasForward(
            contract=gas_contract(), tenor=e.GasTenor(kind="month", year=2027, month=10), convention=eu_gas,
            delivery_point=e.GasDeliveryPoint(pipeline="NEL", entry_point="GREIFSWALD", exit_point="RADEBURG"),
            daily_quantity=q(240, "MWh"), heating_value=hv,
            transport=(e.TransportAdjustment(kind="tariff", reference="entry-exit tariff", amount="1.20"),
                       e.TransportAdjustment(kind="fuel_retention", reference="compressor fuel", amount="0.005")))
        assert forward.to_energy(q(1_000_000, "m^3")) == q(11_000, "MWh")
        assert forward.to_volume(q(11_000, "MWh")) == q(1_000_000, "m^3")
        assert forward.delivered_after_retention(q(1_000, "MWh")) == q(995, "MWh")
        price = p.resolve_forward_price(forward.priced_terms(), context=CTX)
        assert price.unit_price == Decimal("31.20")
        assert forward.daily_requirements(PERIOD_CONTEXT)[0].location == "RADEBURG"

    def test_oil_indexed_gas_contract(self, eu_gas) -> None:
        oil = e.oil_indexed_price((fixing("BRENT-1", date(2027, 6, 30)),), slope="0.12", constant="1",
                                  indexation_reference="GSA 9.1", currency="USD", quotation_unit="USD/MMBtu")
        forward = e.NaturalGasForward(contract=gas_contract(price=oil, quote="USD/MMBtu"),
                                      tenor=e.GasTenor(kind="month", year=2027, month=10), convention=eu_gas,
                                      delivery_point=HUB, daily_quantity=q(240, "MWh"))
        assert forward.fixings()[0].name == "oil:BRENT-1"


# --------------------------------------------------------------------------- 14.4 LNG


def lng(basis="des", **terms):
    definition = instrument("LNG-1", commodity="LNG", quantity=3_400_000, unit="MMBtu", quote="USD/MMBtu")
    base = {"contract": c.deliverable(definition, direction="buy"),
            "cargo": cargo("LNG-1", q(170_000, "m^3")), "basis": basis, "contracted_capacity": q(170_000, "m^3"),
            "boil_off": e.BoilOffAllowance(daily_rate="0.0015", excess_for_account_of="SELLER", reference="SPA 12"),
            "terminals": (e.TerminalRestriction(terminal_id="FOS", maximum_capacity=q(160_000, "m^3")),
                          e.TerminalRestriction(terminal_id="ZEEBRUGGE", approved_vessels=frozenset({"ARCTIC"})))}
    base.update(terms)
    return e.LNGCargoForward(**base)


HV_LNG = e.HeatingValue(measurement_reference="DISCHARGE-GC", value=Decimal("54.5"), energy_unit="MJ",
                        per_unit="kg", basis=CalorificBasis.GCV_HHV)


class TestLNG:
    def test_capacity_mass_and_energy_stay_distinct(self) -> None:
        cargo_forward = lng()
        measured = cargo_forward.quantities(loaded_mass=q(72_000, "t"), discharged_mass=q(70_000, "t"))
        assert measured.boil_off == q(2_000, "t") and measured.payable_energy is None
        payable = cargo_forward.payable_energy(measured, HV_LNG, target_unit="GJ")
        assert payable.payable_energy == q(3_815_000, "GJ")  # discharged mass for DES
        assert payable.contracted_capacity == q(170_000, "m^3")
        with pytest.raises(ForwardValidationError, match="liquid volume"):
            e.LNGQuantities(cargo_id="CARGO-1", contracted_capacity=q(1, "t"))
        with pytest.raises(ForwardValidationError, match="mass"):
            cargo_forward.quantities(loaded_mass=q(70_000, "m^3"))

    def test_boil_off_allowance(self) -> None:
        cargo_forward = lng()
        measured = cargo_forward.quantities(loaded_mass=q(72_000, "t"), discharged_mass=q(70_000, "t"))
        assessed = cargo_forward.assess_boil_off(measured, voyage_days=15)
        assert assessed.allowed == q(1_620, "t") and assessed.excess == q(380, "t")
        assert assessed.excess_for_account_of == "SELLER"

    def test_terminals_destinations_and_election_right(self) -> None:
        cargo_forward = lng()
        assert any("maximum" in problem for problem in cargo_forward.terminal_problems("FOS"))
        assert cargo_forward.terminal_problems("ZEEBRUGGE", vessel="ARCTIC") == ()
        assert cargo_forward.terminal_problems("ZEEBRUGGE", vessel="OTHER")
        assert cargo_forward.terminal_problems("EMBARGOED")
        right = cargo_forward.destination_right("BUYER")
        assert set(right.right.options) == {"FOS", "ZEEBRUGGE"}

    def test_provisional_and_final_invoices(self) -> None:
        cargo_forward = lng()
        provisional = cargo_forward.provisional_invoice(q(3_400_000, "MMBtu"), Decimal("10.00"))
        assert provisional.amount == Money(amount=34_000_000, currency="USD")
        measured = cargo_forward.quantities(loaded_mass=q(72_000, "t"), discharged_mass=q(70_000, "t"),
                                            payable_energy=q(3_500_000, "MMBtu"))
        final = cargo_forward.final_invoice(measured, Decimal("10.20"), provisional=provisional)
        assert final.amount == Money(amount=35_700_000, currency="USD")
        assert final.amount_due == Money(amount=1_700_000, currency="USD") and final.supersedes is provisional

    def test_fob_pays_on_loaded_mass_and_programmes_order_cargoes(self) -> None:
        fob = lng("fob")
        assert fob.payable_stage == "loaded"
        later = lng(cargo=CargoTerms("CARGO-2", "LNG-1", delivery_month(2027, 5),
                                     DeliveryWindow("LOAD2", at(2027, 5, 10), at(2027, 5, 12), WindowKind.LOADING),
                                     q(170_000, "m^3"), "LOAD-TERM"))
        programme = e.LNGCargoProgramme("STRIP-27", (later, lng()))
        assert [item.cargo.cargo_id for item in programme.cargoes] == ["CARGO-1", "CARGO-2"]
        assert programme.total_capacity() == q(340_000, "m^3")
        assert programme.by_month() == {"2027-04": ("CARGO-1",), "2027-05": ("CARGO-2",)}
        with pytest.raises(ForwardValidationError, match="distinct"):
            e.LNGCargoProgramme("DUP", (lng(), lng()))


# --------------------------------------------------------------------------- 14.5 LPG


class TestLPG:
    MIX = e.LPGComposition({"propane": "0.6", "butane": "0.4"})

    def test_composition_pricing_and_component_masses(self) -> None:
        propane, butane = fixing("C3", date(2027, 4, 15)), fixing("C4", date(2027, 4, 15))
        terms = e.composition_price(self.MIX, {"propane": propane, "butane": butane}, premium=15,
                                    currency="USD", quotation_unit="USD/t")
        price = p.resolve_forward_price(terms, context=CTX, observations=(
            observation(propane, 600, unit="USD/t"), observation(butane, 650, unit="USD/t")))
        assert price.unit_price == Decimal(635)  # 0.6 x 600 + 0.4 x 650 + 15
        forward = e.LPGForward(contract=physical(commodity="LPG", quantity=44_000, unit="t", price=terms),
                               cargo_type="mixed", composition=self.MIX, freight_obligation="CP-VLGC-77",
                               freight_adjustment=location_adjustment(-40, "freight to destination"))
        assert forward.component_masses(q(44_000, "t"))[e.LPGComponent.PROPANE] == q(26_400, "t")
        assert forward.payable_mass(loaded=q(43_900, "t")) == q(43_900, "t")

    def test_cargo_types_match_their_composition(self) -> None:
        with pytest.raises(ForwardValidationError, match="all propane"):
            e.LPGForward(contract=physical(commodity="LPG", unit="t", quote="USD/t"), cargo_type="propane",
                         composition=self.MIX)
        with pytest.raises(ForwardValidationError, match="sum to one"):
            e.LPGComposition({"propane": "0.6", "butane": "0.3"})
        with pytest.raises(ForwardValidationError, match="mass"):
            e.LPGForward(contract=physical(commodity="LPG", quote="USD/t"), cargo_type="mixed", composition=self.MIX)


# --------------------------------------------------------------------------- 14.6 electricity


PEAK = load_product("SYNTHETIC.MKT.PEAK", kind="peakload", weekdays=(0, 1, 2, 3, 4),
                    time_windows=((time(8), time(20)),))


def power_contract(price=None, *, quantity=10, unit="MW"):
    definition = ForwardInstrument(
        instrument_id="PWR", commodity=CommodityReference(commodity_id="POWER"),
        specification=SpecificationReference(specification_id="POWER-SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit),
        pricing_terms=price or p.fixed_price(80, currency="EUR", quotation_unit="EUR/MWh"),
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 1, 1), delivery_end=date(2027, 12, 31)),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency="EUR"),
        maturity_date=date(2027, 12, 31),
    )
    return c.deliverable(definition, direction="buy")


@pytest.fixture
def utc_power():
    return create_power_convention("SYNTHETIC.POWER", timezone="UTC", resolution=timedelta(hours=1), **META)


POINT = e.PowerSettlementPoint(location_id="ZONE-A", location_type="zone", bidding_zone="ZONE-A")


def power(convention, product, tenor="2027-01", **terms):
    return e.ElectricityForward(contract=terms.pop("contract", None) or power_contract(), product=product,
                                convention=convention, tenor=tenor, settlement_point=POINT, **terms)


class TestElectricity:
    def test_baseload_peak_and_off_peak(self, utc_power) -> None:
        rate = FlowRate(10, "MW")
        base = power(utc_power, "baseload", power=rate).contracted_energy(PERIOD_CONTEXT)
        assert base == q(7_440, "MWh")  # 31 days x 24 h x 10 MW
        peak = power(utc_power, "peakload", power=rate, peak_product=PEAK).contracted_energy(PERIOD_CONTEXT)
        off = power(utc_power, "off_peak", power=rate, peak_product=PEAK).contracted_energy(PERIOD_CONTEXT)
        assert peak == q(21 * 12 * 10, "MWh") and peak + off == base
        with pytest.raises(ForwardValidationError, match="own peak product"):
            power(utc_power, "peakload", power=rate)

    def test_daylight_saving_day_has_23_hours(self) -> None:
        berlin = create_power_convention("SYNTHETIC.DE", timezone="Europe/Berlin", resolution=timedelta(hours=1),
                                         **META)
        march = power(berlin, "baseload", power=FlowRate(10, "MW"), tenor="2027-03")
        by_day = march.delivery(PERIOD_CONTEXT).by_day()
        assert by_day[date(2027, 3, 28)] == q(230, "MWh") and by_day[date(2027, 3, 27)] == q(240, "MWh")
        quarter_hours = march.schedule(PERIOD_CONTEXT, resolution=timedelta(minutes=15))
        assert sum(1 for i in quarter_hours.intervals if i.delivery_date == date(2027, 3, 28)) == 92

    def test_fixed_volume_block_and_renewable_profile(self, utc_power) -> None:
        fixed = power(utc_power, "fixed_volume", volume=q(1_000, "MWh"),
                      contract=power_contract(quantity=1_000, unit="MWh"))
        assert fixed.contracted_energy(PERIOD_CONTEXT) == q(1_000, "MWh")  # exact over 744 hours
        block_product = load_product("BLOCK.MORNING", kind="custom", weekdays=(0, 1, 2, 3, 4),
                                     time_windows=((time(6), time(10)),))
        block = power(utc_power, "block", power=FlowRate(5, "MW"), block_product=block_product)
        assert block.contracted_energy(PERIOD_CONTEXT) == q(21 * 4 * 5, "MWh")
        profile = {at(2027, 1, 1, h): q(h, "MWh") for h in range(24)}
        day = power(utc_power, "renewable_profile", tenor="2027-01-01", profile=profile,
                    contract=power_contract(quantity=276, unit="MWh"))
        assert day.contracted_energy(PERIOD_CONTEXT) == q(276, "MWh")
        del profile[at(2027, 1, 1, 12)]
        with pytest.raises(MissingForwardInputError, match="1 intervals"):
            power(utc_power, "renewable_profile", tenor="2027-01-01", profile=profile,
                  contract=power_contract(quantity=276, unit="MWh")).delivery(PERIOD_CONTEXT)

    def test_pay_as_produced_follows_revised_meter_readings(self, utc_power) -> None:
        asset = power(utc_power, "pay_as_produced", generation_share="0.5", asset_reference="WINDFARM-1",
                      loss_factor="0.98", contract=power_contract(quantity=1, unit="MWh"))
        hour = at(2027, 1, 1, 0)
        from commodex.core.calendar.types import TimeInterval

        first = MeterReading("R1", TimeInterval(hour, hour + timedelta(hours=1)), q(100, "MWh"), at(2027, 1, 2))
        revised = MeterReading("R2", TimeInterval(hour, hour + timedelta(hours=1)), q(110, "MWh"), at(2027, 1, 9),
                               supersedes="R1")
        assert asset.produced([first], as_of=at(2027, 1, 3)).contracted == q(49, "MWh")
        assert asset.produced([first, revised]).contracted == q(Decimal("53.9"), "MWh")
        with pytest.raises(ForwardValidationError, match="metered generation"):
            asset.delivery(PERIOD_CONTEXT)

    def test_zones_cross_border_and_negative_prices(self, utc_power) -> None:
        negative = power_contract(p.fixed_price(-5, currency="EUR", quotation_unit="EUR/MWh"))
        assert power(utc_power, "baseload", power=FlowRate(10, "MW"), contract=negative).instrument.pricing_terms \
            .fixed_price == -5
        with pytest.raises(ForwardValidationError, match="excludes negative prices"):
            power(utc_power, "baseload", power=FlowRate(10, "MW"), contract=negative, negative_prices_permitted=False)
        link = e.CrossBorderDelivery(from_zone="ZONE-A", to_zone="ZONE-B", interconnector="IC-1")
        assert power(utc_power, "baseload", power=FlowRate(10, "MW"), bidding_zones=("ZONE-A", "ZONE-B"),
                     cross_border=link).cross_border.to_zone == "ZONE-B"
        with pytest.raises(ForwardValidationError, match="bidding zones"):
            power(utc_power, "baseload", power=FlowRate(10, "MW"), cross_border=link)


# --------------------------------------------------------------------------- 14.7 other energy commodities


class TestOtherEnergy:
    def test_coal_calorific_and_moisture_adjustments(self) -> None:
        contract = physical(commodity="COAL", quantity=75_000, unit="t", quote="USD/t")
        pro_rata = e.CoalForward(contract=contract, coal_type="thermal", moisture=e.MoistureTerms(
            base_moisture_pct=10, allow_moisture_gain=False), calorific=e.CalorificAdjustment(
            base_value=6000, unit="kcal/kg", basis="net_as_received", rejection_below=5500))
        assert pro_rata.calorific_price(120, 5850, basis="net_as_received").unit_price == Decimal("117.0000")
        assert pro_rata.calorific_price(120, 5400, basis="net_as_received").rejectable
        with pytest.raises(ForwardValidationError, match="contract uses"):
            pro_rata.calorific_price(120, 6100, basis="gross_as_received")
        payable = pro_rata.payable_tonnage(q(75_000, "t"), actual_moisture_pct=12)
        assert payable.unit == "t" and round(payable.magnitude, 2) == Decimal("73333.33")  # 75,000 x 88/90
        stepped = e.CalorificAdjustment(base_value=6000, unit="kcal/kg", basis="net_as_received", method="stepped",
                                        step=100, amount_per_step=Decimal("1.50"))
        assert stepped.adjust(120, 5850, basis="net_as_received").unit_price == Decimal("118.50")  # one whole step

    def test_biofuel_premium_only_on_certified_quantity(self) -> None:
        contract = physical(commodity="HVO", quantity=10_000, unit="t", quote="USD/t")
        fuel = e.BiofuelForward(contract=contract, product="renewable_diesel", feedstock="used cooking oil",
                                requirement=e.SustainabilityRequirement(scheme="ISCC-EU", minimum_ghg_saving="0.65"),
                                premium=e.SustainabilityPremium(scheme="ISCC-EU", amount=40, reference="premium 3.1"))
        certificates = [
            e.SustainabilityCertificate(certificate_id="C1", scheme="ISCC-EU", quantity=q(6_000, "t"),
                                        feedstock="used cooking oil", ghg_saving="0.80"),
            e.SustainabilityCertificate(certificate_id="C2", scheme="ISCC-EU", quantity=q(3_000, "t"),
                                        ghg_saving="0.50"),
            e.SustainabilityCertificate(certificate_id="C3", scheme="OTHER", quantity=q(1_000, "t")),
        ]
        covered = fuel.certified_quantity(certificates, q(9_800, "t"))
        assert covered.certified == q(6_000, "t") and covered.uncertified == q(3_800, "t")
        assert set(covered.rejected) == {"C2", "C3"}
        assert fuel.premium_amount(certificates, q(9_800, "t")) == Money(amount=240_000, currency="USD")
        with pytest.raises(ForwardValidationError, match="matching scheme"):
            e.BiofuelForward(contract=contract, product="biodiesel", feedstock="rapeseed",
                             premium=e.SustainabilityPremium(scheme="ISCC-EU", amount=40, reference="x"))

    def test_hydrogen_purity_and_energy_content(self) -> None:
        hv = e.HeatingValue(measurement_reference="LHV", value=Decimal(120), energy_unit="MJ", per_unit="kg",
                            basis=CalorificBasis.NCV_LHV)
        h2 = e.HydrogenForward(contract=physical(commodity="H2", quantity=1_000, unit="t", quote="EUR/kg"),
                               form="pipeline", minimum_purity="99.97", heating_value=hv)
        assert h2.purity_breach("99.90") and h2.purity_breach("99.98") is None
        assert h2.energy_of(q(1, "t"), target_unit="MJ") == q(120_000, "MJ")
        with pytest.raises(ForwardValidationError, match="names the carrier"):
            e.HydrogenForward(contract=physical(commodity="H2", unit="t", quote="EUR/kg"), form="carrier",
                              minimum_purity="99.97")

    def test_low_emissions_ammonia(self) -> None:
        contract = physical(commodity="NH3", quantity=20_000, unit="t", quote="USD/t")
        with pytest.raises(ForwardValidationError, match="emissions specification"):
            e.AmmoniaForward(contract=contract, ammonia_type="low_emissions")
        low = e.AmmoniaForward(contract=contract, ammonia_type="low_emissions", emissions_reference="CERT-SCHEME-1",
                               emissions_limit=e.QualityLimit(attribute_id="kgco2e_per_t", unit="kg/t", maximum=500))
        assert low.check_quality({}).conforms is None
        assert low.check_quality({"kgco2e_per_t": 650}).conforms is False
        assert e.AmmoniaForward(contract=contract, ammonia_type="conventional").check_quality({}).conforms is True

    def test_nuclear_fuel_eligibility(self) -> None:
        contract = physical(commodity="UF6", quantity=50_000, unit="kg", quote="USD/kg")
        enriched = e.NuclearFuelForward(
            contract=contract, material="enriched_uf6", quantity_basis="contained_uranium",
            transfer_method="book_transfer", facility="ENRICHER-A", eligible_facilities={"ENRICHER-A", "ENRICHER-B"},
            excluded_origins={"ORIGIN-X"},
            assay_range=e.QualityLimit(attribute_id="u235_assay", unit="wt%", minimum="3.0", maximum="5.0"))
        assert enriched.eligibility_problems(origin="ORIGIN-Y", assay="4.4") == ()
        problems = enriched.eligibility_problems(origin="ORIGIN-X", facility="OTHER", assay="5.5")
        assert len(problems) == 3
        assert e.NuclearFuelForward.contained_uranium(q(1_000, "kg"), "0.848") == q(848, "kg")
        with pytest.raises(ForwardValidationError, match="assay range"):
            e.NuclearFuelForward(contract=contract, material="enriched_uf6", quantity_basis="compound_mass",
                                 transfer_method="physical_delivery")

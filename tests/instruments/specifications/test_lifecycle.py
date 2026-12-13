import json
from dataclasses import replace
from datetime import date

import pytest

from commodex.core.calendar.cycles.base import ContractCycleRegistry, get_contract_cycle
from commodex.core.calendar.cycles.listing_rules import (
    ConsecutiveDayRule, ConsecutiveWeekRule, SerialListingRule,
)
from commodex.core.calendar.tenors import CalendarYear, DailyTenor, ISOWeek, Season
from commodex.core.calendar.cycles.generation import generate_contract_tenors
from commodex.core.calendar.expiry.rule_registry import ExpiryRuleRegistry
from commodex.core.calendar.lifecycle.event_graphs import build_lifecycle_graph
from commodex.core.calendar.lifecycle.types import ContractDateRule, ContractReference
from commodex.core.calendar.prompts.resolution import resolve_prompt_code
from commodex.core.calendar.types import DateRange, DeliveryPeriod, YearMonth, YearQuarter
from commodex.instruments.specifications import (
    LifecycleSpecification, ProductSpecification, SpecificationOverride,
)
from commodex.instruments.specifications.lifecycle import (
    AmendmentPolicy, ContractCycleReference, ContractEventType, IntradayTenor,
    LifecycleEvent, LifecycleRule, ListingSpecification, PromptSpecification,
    expiry_event, first_delivery, fixing, last_delivery, last_trade, termination_event,
)


DAY = date(2027, 1, 4)


def product(lifecycle, **kwargs):
    return ProductSpecification(
        specification_id="TEST:P", version="1", product_id="P", commodity_id="X",
        name="Synthetic", instrument_type="future", market_type="exchange",
        quotation={"currency": "USD"}, quantity={"unit": "bbl"}, lifecycle=lifecycle,
        settlement={"type": "cash"}, **kwargs,
    )


def round_trip(terms):
    original = product(terms)
    restored = ProductSpecification.from_dict(json.loads(json.dumps(original.to_dict())))
    assert restored == original
    assert restored.fingerprint() == original.fingerprint()


def test_all_events_are_independent_in_calendar_graph():
    rules = [LifecycleRule(event, event.name, fixed_date=date(2027, 1, i))
             for i, event in enumerate(LifecycleEvent, 1)]
    terms = LifecycleSpecification("P", rules)
    rules.clear()
    registry = ExpiryRuleRegistry()
    registry.register_many(rules=terms.resolve_rules(on_date=DAY),
                           definitions=[terms.calendar_definition()])
    contract = ContractReference("TEST:C", "P", YearMonth(2027, 1))
    lifecycle = build_lifecycle_graph(contract, registry=registry, strict=False).evaluate()
    values = {event.event_type: event.value for event in lifecycle.events}
    assert len(values) == len(LifecycleEvent)
    assert len({values[k] for k in ("LTD", "EXP", "FDD", "FSD", "EXTERNAL", "DELST")}) == 6
    assert values == {rule.event_type: rule.fixed_date for rule in terms.rules}
    round_trip(terms)


def test_repeated_fixings_and_registry_identity():
    registry = ExpiryRuleRegistry()
    registry.register_rule(ContractDateRule("FIX1", "P", ContractEventType.FIX,
                                            occurrence_index=1))
    terms = LifecycleSpecification("P", [fixing("FIX0", fixed_date=DAY),
                                         fixing("FIX1", occurrence_index=1)])
    assert terms.get_rule(LifecycleEvent.FIXING, 1).rule_id == "FIX1"
    assert terms.resolve_rules(on_date=DAY, registry=registry)[1].occurrence_index == 1
    with pytest.raises(ValueError, match="match"):
        LifecycleSpecification("P", [expiry_event("FIX1")]).resolve_rules(
            on_date=DAY, registry=registry)


@pytest.mark.parametrize("kind,rule,expected", [
    ("consecutive_daily", ConsecutiveDayRule(3, business_days_only=False), DailyTenor),
    ("consecutive_weekly", ConsecutiveWeekRule(3), ISOWeek),
    ("serial", SerialListingRule(3), YearMonth),
])
def test_rule_based_cycle(kind, rule, expected):
    registry = ContractCycleRegistry()
    cycle = replace(get_contract_cycle("CBOT.CORN.ZC"), cycle_id="TEST", product_id="P",
                    cycle_type=kind, listing_rules=(rule,))
    registry.register_contract_cycle(cycle)
    listing = ListingSpecification(cycle=ContractCycleReference("TEST", cycle.version))
    terms = LifecycleSpecification("P", listing=listing)
    result = terms.resolve_listings(registry=registry, reference_date=DAY)
    assert len(result) == 3
    assert all(isinstance(tenor, expected) for tenor in result)
    round_trip(terms)


@pytest.mark.parametrize("kind,expected", [
    ("monthly", YearMonth), ("quarterly", YearQuarter),
    ("annual", CalendarYear), ("seasonal", Season),
])
def test_standard_cycle(kind, expected):
    registry = ContractCycleRegistry()
    cycle = replace(get_contract_cycle("CBOT.CORN.ZC"), cycle_id="TEST", product_id="P",
                    cycle_type=kind, tenor_type=kind, eligible_months=frozenset(range(1, 13)),
                    listing_rules=())
    registry.register_contract_cycle(cycle)
    listing = ListingSpecification(cycle=ContractCycleReference("TEST"))
    result = listing.resolve("P", registry=registry, start=DAY, count=3)
    assert len(result) == 3
    assert all(isinstance(tenor, expected) for tenor in result)


def test_agricultural_cycle_delegates_to_calendar():
    cycle = ContractCycleReference("CBOT.CORN.ZC")
    terms = LifecycleSpecification("CBOT.ZC", listing=ListingSpecification(cycle=cycle))
    assert terms.resolve_listings(start=DAY, count=5) == generate_contract_tenors(
        cycle.cycle_id, start=DAY, count=5)
    with pytest.raises(ValueError, match="product"):
        cycle.generate("OTHER", start=DAY, count=5)


@pytest.mark.parametrize("code,product_id", [("3M", "CAD"), ("BOM", "P")])
def test_prompt(code, product_id):
    listing = ListingSpecification(prompt=PromptSpecification(code))
    terms = LifecycleSpecification(product_id, listing=listing)
    assert terms.resolve_listings(reference_date=DAY) == (
        resolve_prompt_code(code, product_id=product_id, reference_date=DAY),)


def test_otc_hourly_and_continuous_terms():
    period = DeliveryPeriod(DateRange(DAY, date(2027, 2, 1)))
    hourly = IntradayTenor.hour_block(DAY, 3)
    source = [DAY, hourly, period]
    terms = LifecycleSpecification("P", listing=ListingSpecification(tenors=source))
    source.clear()
    maturity, block, continuous = terms.resolve_listings()
    assert (maturity, block, continuous.period) == (DAY, hourly, period)
    round_trip(terms)


def test_weather_and_contract_override():
    original = LifecycleSpecification("P", [last_trade("LTD")])
    with pytest.raises(ValueError, match="observation_period"):
        product(original, commodity_sector="weather", underlying={"observation_index": "TEST"})
    revised = LifecycleSpecification("P", [termination_event(
        "END", fixed_date=DAY, amendment_policy=AmendmentPolicy.EXPLICIT_OVERRIDE_ONLY)],
        observation_period=DateRange(DAY, date(2027, 2, 1)))
    product(revised, commodity_sector="weather", underlying={"observation_index": "TEST"})
    spec = product(original)
    override = SpecificationOverride(spec.reference, "C1", {"lifecycle": revised}, "Agreed")
    assert spec.with_override(override).lifecycle == revised
    assert spec.lifecycle == original
    round_trip(revised)


def test_invalid_declarations():
    with pytest.raises(ValueError, match="Duplicate"):
        LifecycleSpecification("P", [fixing("A"), fixing("B")])
    with pytest.raises(ValueError, match="follows"):
        LifecycleSpecification("P", [first_delivery("A", fixed_date=DAY),
                                     last_delivery("B", fixed_date=date(2026, 12, 31))])
    with pytest.raises(ValueError, match="another product"):
        product(LifecycleSpecification("OTHER", [expiry_event("A")]))
    with pytest.raises(ValueError, match="exactly one"):
        ListingSpecification(prompt=PromptSpecification("BOM"), tenors=[DAY])

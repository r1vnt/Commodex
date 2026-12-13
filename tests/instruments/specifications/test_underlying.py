import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from commodex.core.calendar.lifecycle.types import ContractEvent, ContractLifecycle, ContractReference
from commodex.core.calendar.rolling.exceptions import RollInformationLeakError
from commodex.core.calendar.rolling.types import RollContract
from commodex.core.calendar.tenors import PromptDateTenor
from commodex.core.calendar.types import DateRange, UTCTimestamp, YearMonth
from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.specifications import (
    ProductSpecification, SpecificationContext, SpecificationReference, SpecificationRegistry,
    SpecificationSnapshot,
)
from commodex.instruments.specifications.quotation import PriceUnit, QuotationSpecification, TickSizeSpecification
from commodex.instruments.specifications.underlying import (
    BasketLeg, BasketUnderlying, BenchmarkUnderlying, CommodityUnderlying, EntitlementUnderlying,
    ExternalUnderlying, FuturesUnderlying, IndexUnderlying, PublishedReference, SpreadUnderlying,
    UnderlyingSchedule, UnderlyingSpecification as U, WeatherUnderlying, resolve_reference, select_contract,
)

DAY = date(2027, 1, 4)
NOW = datetime(2027, 1, 4, 12, tzinfo=UTC)
LATER = datetime(2027, 1, 5, 12, tzinfo=UTC)


def contract(name, month, *, tenor=None, known=NOW):
    reference = ContractReference(name, "F", tenor or YearMonth(2027, month))
    maturity = UTCTimestamp(datetime(2027, month, 1, tzinfo=UTC))
    event = ContractEvent(name, "LTT", 0, maturity, "required", "calculated", "last", "1")
    lifecycle = ContractLifecycle(reference, "1", (event,), (), "physical", UTCTimestamp(NOW),
                                  UTCTimestamp(NOW), "test", "complete")
    return RollContract(reference, lifecycle, maturity, listed_at=NOW, listing_known_at=known)


def product(name, underlying=None, unit="bbl", currency="USD", **terms):
    return ProductSpecification(
        specification_id=name, version="1", product_id=name, commodity_id="X",
        instrument_type="future", market_type="exchange", name=name,
        quotation=QuotationSpecification(TickSizeSpecification(Decimal("0.01"), unit, currency)),
        quantity={"unit": unit}, lifecycle={"monthly": True}, settlement={"type": "cash"},
        underlying=underlying, **terms,
    )


def check_round_trip(spec):
    restored = ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored == spec
    assert restored.fingerprint() == spec.fingerprint()


def test_selection_uses_calendar_eligibility_and_listed_tenors():
    march, june = contract("H", 3), contract("M", 6)
    inventory = [june, contract("X", 2, known=LATER), march, contract("STOP", 4)]
    def select(mode, **params):
        return select_contract(FuturesUnderlying("F", mode, **params), inventory, as_of=NOW,
                               trading_available=lambda c, at: c.contract_id != "STOP",
                               delivery_period=DateRange(date(2027, 6, 1), date(2027, 7, 1)),
                               outgoing=march)
    assert select("front_month") == march
    assert select("second_month") == june
    assert select("relative_month", month_offset=1) == june
    assert select("delivery_matched") == june
    assert select("fixed_contract", instrument_id="H") == march
    assert select("rolling") == june
    with pytest.raises(LookupError):
        select("fixed_contract", instrument_id="X")
    with pytest.raises(ValueError):
        select("front_month", instrument_id="H")
    inventory[0] = replace(june, lifecycle=replace(june.lifecycle, as_of=UTCTimestamp(LATER)))
    with pytest.raises(RollInformationLeakError):
        select("front_month")


def test_prompt_date():
    prompt = date(2027, 4, 1)
    c = contract("P", 4, tenor=PromptDateTenor(prompt))
    source = FuturesUnderlying("F", "fixed_prompt_date", prompt_date=prompt)
    assert select_contract(source, [c], as_of=NOW, trading_available=lambda *_: True) == c


def test_applicability_checks_effective_date_and_publication_separately():
    terms = UnderlyingSchedule([
        U(CommodityUnderlying("X"), effective_period=EffectivePeriod(start=DAY), published_at=LATER)
    ])
    spec = product("P", terms)
    registry = SpecificationRegistry()
    registry.register(spec)
    for day, cutoff in ((date(2027, 1, 3), LATER), (DAY, NOW), (None, LATER)):
        with pytest.raises(LookupError):
            registry.resolve("P", context=SpecificationContext(effective_date=day, as_of=cutoff))
    assert registry.resolve("P", context=SpecificationContext(
        effective_date=DAY, as_of=LATER)).specification == spec


def test_transitive_version_selection_and_staggered_replacement():
    first = product("F", effective_period=EffectivePeriod(end=DAY))
    second = first.with_version("2", effective_period=EffectivePeriod(start=DAY))
    middle = product("MID", U(SpecificationReference("F")))
    root = product("P", U(SpecificationReference("MID")))
    snapshot = SpecificationSnapshot([first, second, middle])
    assert root.validate_dependencies(snapshot, effective_date=DAY) == (second.reference, middle.reference)
    assert set(root.validate_dependencies(snapshot)) == {first.reference, second.reference, middle.reference}
    pinned = product("P", U(first.reference))
    with pytest.raises(LookupError):
        pinned.validate_dependencies(snapshot)


def test_visibility_of_observations_and_basket():
    definition = U(BasketUnderlying([BasketLeg(U(BenchmarkUnderlying("A")), 1),
                                     BasketLeg(U(ExternalUnderlying("B")), 2)]))
    rows = [PublishedReference("A", DAY, "original", NOW, NOW),
            PublishedReference("A", DAY, "revision", LATER, LATER),
            PublishedReference("B", DAY, "external", NOW, NOW)]
    selected = resolve_reference(definition, effective_date=DAY, as_of=NOW, observations=iter(rows))
    assert selected == (rows[0], rows[2])
    with pytest.raises(LookupError):
        resolve_reference(definition, effective_date=DAY, as_of=NOW,
                          observations=[rows[0], replace(rows[2], recorded_at=LATER)])
    check_round_trip(product("P", definition))


def test_temporal_cycle_and_gap():
    change = date(2027, 6, 1)
    schedule = UnderlyingSchedule([
        U(SpecificationReference("B"), effective_period=EffectivePeriod(start=change)),
        U(CommodityUnderlying("X", "G", "L"), effective_period=EffectivePeriod(end=change)),
    ])
    a = product("A", schedule)
    b = product("B", U(SpecificationReference("A")), effective_period=EffectivePeriod(start=change))
    registry = SpecificationRegistry()
    registry.register(a)
    registry.register(b)
    assert a.validate_dependencies(registry, effective_date=DAY) == ()
    with pytest.raises(ValueError, match="Circular"):
        a.validate_dependencies(registry)
    with pytest.raises(LookupError):
        a.validate_dependencies(SpecificationSnapshot())
    short = product("B", effective_period=EffectivePeriod(change, date(2027, 9, 1)))
    with pytest.raises(LookupError):
        a.validate_dependencies(SpecificationSnapshot([short]))
    check_round_trip(a)


def test_graph_price_and_version_compatibility():
    child = product("F", currency="EUR", published_at=LATER)
    source = FuturesUnderlying("F", "rolling", specification=child.reference)
    parent = product("P", U(source))
    with pytest.raises(ValueError, match="FX"):
        parent.validate_dependencies(SpecificationSnapshot([child]))
    parent = replace(parent, underlying=U(source, fx_benchmark_id="EURUSD"))
    assert parent.validate_dependencies(SpecificationSnapshot([child])) == (child.reference,)
    with pytest.raises(LookupError):
        parent.validate_dependencies(SpecificationSnapshot([child]), effective_date=DAY, as_of=NOW)
    with pytest.raises(ValueError, match="units"):
        parent.validate_dependencies(SpecificationSnapshot([product("F", unit="tonne")]))
    check_round_trip(parent)


def test_relationships_and_effective_dates():
    first = U(IndexUnderlying("FREIGHT", "ROUTE"), PriceUnit("tonne", "USD"))
    second = U(IndexUnderlying("INDEX"), PriceUnit("kg", "USD"))
    check_round_trip(product("P", U(SpreadUnderlying(first, second)), unit="tonne"))
    check_round_trip(product("P", U(SpreadUnderlying(first, second, "ratio")), unit="points"))
    with pytest.raises(ValueError, match="units"):
        product("P", U(SpreadUnderlying(first, second)))
    with pytest.raises(ValueError, match="Overlapping"):
        UnderlyingSchedule([first, second])
    with pytest.raises(LookupError):
        replace(first, published_at=LATER).at(DAY, as_of=NOW)
    check_round_trip(product("P", U(EntitlementUnderlying("E", "SCHEME"))))
    check_round_trip(product("P", U(EntitlementUnderlying("E", "SYSTEM", "capacity", "L"))))
    check_round_trip(product("P", U(WeatherUnderlying("INDEX", "STATION"))))

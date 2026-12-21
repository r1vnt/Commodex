from dataclasses import replace

import pytest

from commodex.core.calendar.periods.fixings import FixingSchedule, ScheduledFixing
from commodex.core.units.currencies import FXFixing
from commodex.instruments.spot import SpotValidationError
from commodex.instruments.spot.pricing import scheduled_average

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from commodex.core.calendar.types import TimeInterval
from commodex.instruments.observables.types import (
    ObservableReference, Observation, ObservationKey, ObservationSnapshot, ObservationValue,
)
from commodex.instruments.payoffs.expressions import Constant, ObservableValue
from commodex.instruments.spot.pricing import (
    PriceElection, PriceFixing, PriceStatus, average_price, component_price, cost_plus_price,
    differential_price, elective_price, fixed_price, indexed_price, location_adjustment,
    multi_index_price, provisional_price, quality_adjustment, resolve_spot_price, tiered_price,
)

NOW = datetime(2027, 1, 10, tzinfo=UTC)
DAY = timedelta(days=1)
QUOTE = dict(currency="USD", quotation_unit="USD/bbl")


def fixing(name, index="OIL", day=1, **kw):
    return PriceFixing(name=name, reference=ObservableReference(observable_id=index),
                       key=ObservationKey(observation_date=date(2027, 1, day)), **kw)


def observation(f, price, **kw):
    args = dict(observation_id=f.name, observable_reference=f.reference, observation_key=f.key,
                value=ObservationValue(value_type="decimal", value=D(price), unit="USD/bbl", currency="USD"),
                status="final", published_at=NOW)
    return Observation(**{**args, **kw})


A = fixing("a")
B = fixing("b", day=2)
RECORDS = (observation(A, 70), observation(B, 90))


def resolve(terms, **kw):
    return resolve_spot_price(terms, **{"observations": RECORDS, "as_of": NOW, **kw})


def test_cargo():
    price = indexed_price(A, multiplier=1, differential="1.50",
                          adjustments=[quality_adjustment("-0.50", "ASSAY"), location_adjustment("0.20", "HUB")],
                          correction_reference="POLICY", dispute_reference="CLAUSE", **QUOTE)
    result = resolve(price, observations=[observation(A, "75.00")], payable_quantity=100000, quantity_unit="bbl")
    assert result.is_resolved
    assert result.unit_price == D("76.20")
    assert result.consideration.amount == 7620000
    assert result.correction_reference == "POLICY" and result.dispute_reference == "CLAUSE"


def test_revisions_and_substitution():
    corrected = observation(A, "74.25", observation_id="c", revision_id="2", supersedes_id="a",
                            status="corrected", published_at=NOW + DAY, revised_at=NOW + DAY)
    snapshot = ObservationSnapshot(snapshot_id="HISTORY", as_of=NOW + DAY, observations=(*RECORDS, corrected))
    terms = differential_price(A, "-1", **QUOTE)
    assert resolve_spot_price(terms, snapshot=snapshot, as_of=NOW).unit_price == 69
    later = resolve_spot_price(terms, snapshot=snapshot)
    assert later.unit_price == D("73.25")
    assert later.resolutions[0].selected_revision == "2"
    substitute = fixing("other", "SUB")
    records = [observation(substitute, 55)]
    assert resolve(terms, observations=records).status == PriceStatus.UNRESOLVED
    agreed = indexed_price(replace(A, substitutes=(substitute.reference,)), **QUOTE)
    fallback = resolve(agreed, observations=records)
    assert fallback.unit_price == 55
    assert fallback.resolutions[0].applied_fallbacks


def test_averages():
    assert resolve(average_price([A, B], **QUOTE)).unit_price == 80
    assert resolve(average_price([A, B], volumes=(1, 3), **QUOTE)).unit_price == 85
    intervals = [TimeInterval(NOW, NOW + DAY), TimeInterval(NOW + DAY, NOW + 4 * DAY)]
    assert resolve(average_price([A, B], intervals=intervals, **QUOTE)).unit_price == 85
    missing = resolve(average_price([A, B], **QUOTE), observations=RECORDS[:1])
    assert missing.unit_price is None and missing.outstanding == ("b",)
    for weights in ((0, 0), (-1, 1), (1,)):
        with pytest.raises(SpotValidationError):
            average_price([A, B], weights=weights, **QUOTE)
    with pytest.raises(SpotValidationError):
        average_price([A, replace(A, name="second")], **QUOTE)


def test_calendar_publication():
    schedule = FixingSchedule(schedule_id="JAN", period_id="JAN27", benchmark_id="OIL", as_of=NOW,
        fixings=tuple(ScheduledFixing(fixing_id=f.name, benchmark_id="OIL",
            observation_timestamp=NOW - (9-i) * DAY, scheduled_date=f.key.observation_date,
            expected_publication_timestamp=NOW + i * DAY, weight=1 + 2*i) for i, f in enumerate((A,B))))
    terms = scheduled_average(schedule, **QUOTE)
    assert resolve(terms).outstanding == ("b",)
    assert resolve(terms, as_of=NOW + DAY).unit_price == 85


def test_election():
    terms = elective_price(Constant(65, "USD/bbl"), ObservableValue("a", "USD/bbl"),
                           window=TimeInterval(NOW, NOW+DAY), fixings=(A,), **QUOTE)
    assert resolve(terms).outstanding == ("price_election",)
    decision = PriceElection(choose_first=True, elected_at=NOW)
    selected = resolve(terms, election=decision, observations=[])
    assert selected.unit_price == 65 and not selected.resolutions
    assert resolve(terms, election=replace(decision, choose_first=False)).unit_price == 70
    with pytest.raises(SpotValidationError):
        resolve(terms, election=replace(decision, elected_at=NOW+DAY), as_of=NOW+DAY)


def test_currency_and_provisional_price():
    terms = provisional_price("-0.125", final_terms=indexed_price(A, **QUOTE))
    options = dict(payable_quantity=100, quantity_unit="bbl", settlement_currency="EUR")
    unresolved = resolve(terms, observations=[], **options)
    assert unresolved.unit_price is None
    temp = resolve(terms, provisional=True, **options)
    assert temp.status == PriceStatus.PROVISIONAL and temp.consideration.amount == D("-12.5")
    assert temp.settlement_amount is None and temp.outstanding == ("fx:USD/EUR",)
    fx = FXFixing(base="USD", quote="EUR", rate=D("0.90"), timestamp=NOW, source="EXAMPLE",
                  tenor="spot", methodology="contract")
    final = resolve(terms, fx_fixing=fx, **options)
    assert final.status == PriceStatus.FINAL and final.settlement_amount.amount == 6300
    assert resolve(terms, fx_fixing=replace(fx, timestamp=NOW+DAY), **options).settlement_amount is None


def test_component_tiers_and_bounds():
    assert resolve(fixed_price("-0.25", **QUOTE)).unit_price == D("-0.25")
    assert resolve(cost_plus_price(50, margin="0.1", **QUOTE)).unit_price == 55
    assert resolve(indexed_price(A, multiplier="1.5", differential=-2, cap_price=100, **QUOTE)).unit_price == 100
    assert resolve(multi_index_price([(A, 1), (B, -1)], floor_price=-10, **QUOTE)).unit_price == -10
    parts = [(D("0.5"), Constant(20, "USD/bbl")), (2, ObservableValue("b", "USD/bbl"))]
    assert resolve(component_price(parts, fixings=(B,), **QUOTE)).unit_price == 190
    tiered = tiered_price([(0, 10), (100, 8)], quantity_unit="bbl", **QUOTE)
    assert resolve(tiered).outstanding == ("payable_quantity",)
    assert resolve(tiered, payable_quantity=100, quantity_unit="bbl").unit_price == 8
    with pytest.raises(SpotValidationError):
        tiered_price([(0, 10), (0, 8)], quantity_unit="bbl", **QUOTE)


def test_shorthand_units_and_amended_bounds():
    shorthand = dict(currency="USD", quotation_unit="bbl")
    terms = fixed_price("-0.25", **shorthand)
    assert terms.quotation_unit == "USD/bbl"
    assert resolve(terms, payable_quantity=100, quantity_unit="bbl").consideration.amount == -25
    capped = indexed_price(A, cap_price=60, **shorthand)
    assert resolve(capped).unit_price == 60
    assert resolve(replace(capped, cap_price=80)).unit_price == 70
    assert resolve(average_price([A, B], **shorthand)).unit_price == 80


def test_instrument_and_base_interchange():
    from commodex.instruments.base.serialisation import deserialise_terms, serialise_terms
    from commodex.instruments.spot import (
        CommodityReference, QuantityTerms, SpecificationReference, SpotContext, SpotDeliveryTerms,
        SpotInstrument, SpotSettlementTerms,
    )

    instrument = SpotInstrument(
        instrument_id="CRUDE", specification=SpecificationReference(specification_id="OIL.S"),
        commodity=CommodityReference(commodity_id="OIL"), contract_type="physical", trade_date=NOW.date(),
        quantity_terms=QuantityTerms(quantity=100, unit="bbl"),
        pricing_terms=indexed_price(A, differential=2, **QUOTE), delivery_terms=SpotDeliveryTerms(),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery"),
    )
    assert instrument.get_required_observations()[0].reference_id == "OIL"
    restored = deserialise_terms(serialise_terms(instrument.get_terms()))
    assert resolve(restored.pricing).unit_price == 72
    result = replace(instrument, pricing_terms=restored.pricing).resolve_price(
        SpotContext(as_of=NOW), observations=RECORDS, payable_quantity=100,
    )
    assert result.consideration.amount == 7200

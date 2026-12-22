"""Synthetic forward delivery, pricing and settlement schedules."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.calendar.periods.types import (
    OperationalYearDefinition, PricingPeriodContext, PricingPeriodProfile,
)
from commodex.core.calendar.tenors import SeasonDefinition
from commodex.core.calendar.types import DateRange, UTCTimestamp
from commodex.instruments.forwards import (
    CommodityReference, ForwardContext, ForwardDeliveryTerms, ForwardInstrument, ForwardPeriods,
    ForwardQuantityTerms, ForwardSettlementTerms, ForwardValidationError, PartyReference,
    SpecificationReference, StripAllocation, bind_periods, contracts, generate_strip,
    resolve_delivery_period, settle_strip,
)
from commodex.instruments.forwards.periods import as_delivery_period, delivery_dates

STAMP = UTCTimestamp(datetime(2027, 1, 15, 12, tzinfo=UTC))
PROFILE = PricingPeriodProfile(
    "TEST", "UTC", monthly_resolution="calendar", balance_policy="include_current",
    published_at=STAMP, recorded_at=STAMP,
    seasons=(SeasonDefinition("W", "WINTER", 10, 1, 3, 31, True),
             SeasonDefinition("S", "SUMMER", 4, 1, 9, 30, False)),
    operational_years=tuple(OperationalYearDefinition(
        kind, kind, 4, 1, published_at=STAMP, recorded_at=STAMP
    ) for kind in ("gas", "water", "financial", "crop", "marketing")),
)
CTX = PricingPeriodContext(STAMP, STAMP, period_profile=PROFILE, strict=False)
PAY = date(2027, 4, 15)
PARTIES = dict(buyer=PartyReference(party_id="B"), seller=PartyReference(party_id="S"), direction="buy")


def allocation(quantity, price):
    return StripAllocation(quantity_terms=ForwardQuantityTerms(quantity=quantity, unit="bbl"),
                           pricing_terms=contracts.fixed_price(price, currency="USD", quotation_unit="USD/bbl"))


def template():
    terms = allocation(100, 70)
    return ForwardInstrument(
        instrument_id="F", commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="OIL-SPEC"), trade_date=STAMP.value.date(),
        quantity_terms=terms.quantity_terms, pricing_terms=terms.pricing_terms,
        delivery_terms=ForwardDeliveryTerms(), settlement_terms=ForwardSettlementTerms(
            settlement_method="physical", settlement_currency="USD"),
    )


@pytest.mark.parametrize("code,start,end", [
    ("D+1", "2027-01-18", "2027-01-18"), ("W+1", "2027-01-18", "2027-01-24"),
    ("M+1", "2027-02-01", "2027-02-28"), ("2027-03", "2027-03-01", "2027-03-31"),
    ("BOM", "2027-01-15", "2027-01-31"), ("BalQ", "2027-01-15", "2027-03-31"),
    ("Q22027", "2027-04-01", "2027-06-30"), ("H22027", "2027-07-01", "2027-12-31"),
    ("CAL2027", "2027-01-01", "2027-12-31"), ("WINTER2027", "2027-10-01", "2028-03-31"),
    ("Summer 2027", "2027-04-01", "2027-09-30"),
    *((code + "2027", "2027-04-01", "2028-03-31") for code in ("GY", "WY", "FY", "MY", "CY")),
])
def test_tenors(code, start, end):
    p = resolve_delivery_period(code, context=CTX)
    assert tuple(d.isoformat() for d in delivery_dates(p)) == (start, end)
    assert as_delivery_period(p).interval.start == p.start


def test_booked_windows():
    f = bind_periods(template(), context=CTX, delivery="M+2", pricing="M+1",
                     forward_start=date(2027, 2, 1), fixing_dates=(date(2027, 2, 12),),
                     final_price_determination=date(2027, 2, 28), nomination_deadlines=(STAMP.value,),
                     notice_periods=(DateRange(date(2027, 2, 1), date(2027, 2, 5)),),
                     quantity_finalisation=date(2027, 4, 2), payment_dates=(PAY,))
    assert f.delivery_terms.delivery_end == date(2027, 3, 31)
    assert f.periods.pricing.end.value.date() == f.delivery_terms.delivery_start
    later = replace(CTX, reference_timestamp=STAMP + timedelta(days=40), as_of=STAMP + timedelta(days=40))
    with pytest.raises(ForwardValidationError):
        bind_periods(f, context=later, delivery="M+2")
    result = contracts.outright(f, direction="buy").settle(
        ForwardContext(as_of=later.as_of.value), buyer=PARTIES["buyer"], seller=PARTIES["seller"])
    assert result.cashflows[0].payment_date == PAY
    assert result.instrument.periods.delivery.start.value.month == 3


def test_stub_allocation_amend_cancel_and_settle():
    parent = resolve_delivery_period("BalQ", context=CTX)
    allocations = [allocation(20, 70), allocation(30, 71), allocation(50, 72)]
    strip = generate_strip("Q", template(), period=parent, allocations=allocations)
    assert strip.parent_reference.instrument_id == "F"
    assert strip.forwards[0].periods.delivery.is_partial
    revised = strip.amend("Q:2", version=2, pricing_terms=allocation(30, 80).pricing_terms).cancel("Q:1")
    assert len(strip.active_forwards) == 3 and len(revised.active_forwards) == 2
    context = ForwardContext(as_of=STAMP.value)
    result = settle_strip(strip, context, payment_date=PAY, **PARTIES)
    assert [f.amount.value for f in result.cashflows] == [1400, 2130, 3600]
    result = settle_strip(replace(revised, settlement_mode="consolidated"), context,
                          payment_date=PAY, **PARTIES)
    assert [f.amount.value for f in result.cashflows] == [6000]
    assert len(result.obligations) == 3
    with pytest.raises(ForwardValidationError):
        generate_strip("Q", template(), period=parent, allocations=allocations[:2])


def test_irregular_cargo_overlap_and_gap():
    def window(first, last):
        return resolve_delivery_period(DateRange(date(2027, 2, first), date(2027, 2, last)), context=CTX)
    args = dict(period=window(1, 20), child_periods=(window(1, 7), window(5, 15)),
                allocations=[allocation(30, 70), allocation(70, 72)])
    with pytest.raises(ForwardValidationError, match="Overlapping"):
        generate_strip("C", template(), allow_gaps=True, **args)
    with pytest.raises(ForwardValidationError, match="Missing"):
        generate_strip("C", template(), allow_overlaps=True, **args)
    strip = generate_strip("C", template(), allow_overlaps=True, allow_gaps=True, **args)
    assert not strip.overlaps.is_empty() and not strip.gaps.is_empty()


def test_missing_slot_preserves_identity_and_omitted_stub_is_reported():
    parent = resolve_delivery_period("BalQ", context=CTX)
    a = allocation(10, 20)
    strip = generate_strip("Q", template(), period=parent, allocations=[a, None, a], allow_gaps=True)
    assert [child.instrument_id for child in strip.forwards] == ["Q:1", "Q:3"]
    assert not strip.gaps.is_empty()
    full = generate_strip("M", template(), period=parent, allocations=[a, a],
                          partial_policy="full_only", allow_gaps=True)
    assert full.gaps.intervals[0].start == parent.start
    assert full.forwards[0].delivery_terms.delivery_start == date(2027, 2, 1)


def test_payment_schedule_cannot_be_silently_consolidated():
    dates = [PAY, PAY + timedelta(days=5)]
    allocations = [replace(allocation(50, 70), periods=ForwardPeriods(payment_dates=(day,))) for day in dates]
    parent = resolve_delivery_period(DateRange(date(2027, 2, 1), date(2027, 4, 1)), context=CTX)
    strip = generate_strip("FWD", template(), period=parent, allocations=allocations)
    context = ForwardContext(as_of=STAMP.value)
    assert [f.payment_date for f in settle_strip(strip, context, **PARTIES).cashflows] == dates
    with pytest.raises(ForwardValidationError, match="Incompatible"):
        settle_strip(replace(strip, settlement_mode="consolidated"), context, **PARTIES)


def test_unresolved_child_blocks_consolidated_cashflow():
    parent = resolve_delivery_period("M+1", context=CTX)
    strip = generate_strip("C", template(), period=parent, frequency="daily",
                           allocations=lambda _: allocation(1, 70), settlement_mode="consolidated")
    result = settle_strip(strip, ForwardContext(as_of=STAMP.value), **PARTIES,
                          payment_date=PAY, contract_terms={"C:1": {"condition_id": "approval"}})
    assert not result.cashflows
    assert result.determinations[0].outstanding == ("approval",)
    assert len(result.obligations) == 27


@pytest.mark.parametrize("day,hours", [(date(2027, 3, 28), 23), (date(2027, 10, 31), 25)])
def test_hourly_dst(day, hours):
    ctx = replace(CTX, period_profile=replace(PROFILE, timezone="Europe/London", operational_years=()))
    strip = generate_strip("H", template(), period=resolve_delivery_period(day, context=ctx),
                           resolution=timedelta(hours=1), allocations=lambda p: allocation(1, 70))
    assert len({f.periods.delivery.start for f in strip.forwards}) == hours
    assert all(f.delivery_terms.delivery_start == day for f in strip.forwards)

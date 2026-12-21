from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.types import PricingPeriodProfile
from commodex.core.calendar.types import TimeInterval
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.spot import (
    CalendarReference, DeliveryRule, PaymentRule, PricingRule, SpotContext, SpotConvention,
    SpotDates, SpotValidationError, TradingCutoff, resolve_spot_dates,
)

FRIDAY = date(2027, 1, 8)
EXECUTION = datetime(2027, 1, 8, 15, tzinfo=UTC)
DATES = SpotDates(trade_date=FRIDAY, execution_timestamp=EXECUTION)
CAL = CalendarReference(calendar_id="HUB", version="2")
PROFILE = PricingPeriodProfile(
    profile_id="HUB", timezone="Europe/London", weekend_days=(5, 6),
    published_at=EXECUTION, recorded_at=EXECUTION,
)


class Calendars:
    def resolve(self, calendar_id, *, version, effective_date, as_of):
        assert version == "2"
        return BusinessDayCalendar(holidays=(date(2027, 1, 11),))


CTX = SpotContext(as_of=EXECUTION, calendar_resolver=Calendars())


def rule(timing, **options):
    return SpotConvention(
        convention_id="TEST", delivery_rule=DeliveryRule(timing=timing, **options),
        trading_calendar=CAL, delivery_calendar=CAL, payment_calendar=CAL, timezone="Europe/London",
    )


def resolve(convention, dates=DATES, context=CTX, **kwargs):
    return resolve_spot_dates(dates, conventions=convention, context=context, **kwargs)


@pytest.mark.parametrize("timing,options,expected", [
    ("same_day", {}, FRIDAY),
    ("immediate", {}, EXECUTION),
    ("next_day", {}, date(2027, 1, 9)),
    ("day_ahead", {"offset_days": 2}, date(2027, 1, 10)),
    ("next_business_day", {}, date(2027, 1, 12)),
    ("prompt", {"offset_days": 2, "business_days": True}, date(2027, 1, 13)),
    ("custom", {"delivery_date": date(2027, 2, 5)}, date(2027, 2, 5)),
])
def test_delivery_types(timing, options, expected):
    result = resolve(rule(timing, **options))
    assert result.is_resolved, result.unresolved
    assert result.dates.delivery_commencement == expected
    assert result.dates.actual_settlement_date is None


def test_operational_windows():
    result = resolve(replace(rule("within_day"), delivery_profile=PROFILE))
    assert result.is_resolved, result.unresolved
    assert result.dates.delivery_commencement == EXECUTION
    assert result.dates.delivery_completion == datetime(2027, 1, 9, tzinfo=UTC)
    weekend = resolve(replace(rule("weekend"), delivery_profile=PROFILE))
    assert weekend.dates.delivery_completion == datetime(2027, 1, 11, tzinfo=UTC)
    assert weekend.delivery_period.start == result.delivery_period.end
    cargo = TimeInterval(EXECUTION, EXECUTION + timedelta(hours=36))
    assert resolve(rule("cargo_window"), replace(DATES, loading_window=cargo)).dates.delivery_completion == cargo.end.value
    assert not resolve(rule("cargo_window")).is_resolved


def test_market_selection_and_knowledge():
    assert not resolve(()).is_resolved
    assert not resolve(rule("prompt")).is_resolved
    generic = rule("next_day")
    later = replace(rule("same_day"), version="2", region="GB", published_at=EXECUTION + timedelta(days=3))
    context = replace(CTX, jurisdiction="GB", contract_id="C")
    assert resolve([generic, later], context=context).convention == generic
    after = replace(context, as_of=later.published_at)
    assert resolve([generic, later], context=after).convention == later
    override = later.for_contract("C", is_spot=False)
    result = resolve([generic, override, later], context=after)
    assert result.is_spot is False and not result.is_resolved
    assert resolve([generic, override], context=CTX).convention == generic
    assert not resolve(replace(generic, effective_to=FRIDAY)).is_resolved
    assert resolve(replace(generic, effective_from=FRIDAY)).is_resolved
    assert "Ambiguous" in resolve([generic, rule("same_day")]).unresolved[0]


def test_rolling_cutoff_and_partial_resolution():
    rolling = rule("rolling_spot", offset_days=1, renewal_days=7, duration_days=2)
    assert resolve(rolling, cycle=2).dates.delivery_completion == FRIDAY + timedelta(days=16)
    after = replace(rule("same_day"), trade_cutoff=TradingCutoff(local_time=time(15)))
    assert resolve(after).dates.delivery_commencement == date(2027, 1, 12)
    assert not resolve(after, context=SpotContext()).is_resolved
    acceptance = rule("immediate", on_acceptance=True)
    assert not resolve(acceptance).is_resolved
    assert resolve(acceptance, replace(DATES, acceptance_date=FRIDAY)).dates.delivery_commencement == FRIDAY


def test_pricing_invoice_and_payment_are_independent():
    convention = replace(rule("same_day"), pricing_rule=PricingRule(period="WE", profile=PROFILE),
                         payment_rule=PaymentRule(trigger="invoice_receipt", lag=PaymentLag.business_days(2)))
    supplied = replace(DATES, invoice_date=date(2027, 1, 12), price_determination_date=date(2027, 1, 11),
                       inspection_date=FRIDAY, title_transfer_date=FRIDAY, risk_transfer_date=date(2027, 1, 9))
    partial = resolve(convention, supplied)
    assert not partial.is_resolved and partial.dates.payment_due_date is None
    assert partial.dates.delivery_commencement == FRIDAY
    result = resolve(convention, replace(supplied, invoice_receipt_date=date(2027, 1, 13)))
    assert result.is_resolved and result.is_spot, result.unresolved
    assert result.dates.pricing_period.start.value.date() == date(2027, 1, 9)
    assert result.dates.payment_due_date == date(2027, 1, 15)
    assert result.dates.actual_settlement_date is None
    assert supplied.pricing_period is None


def test_dst_and_naive_dates():
    with pytest.raises(SpotValidationError):
        replace(DATES, execution_timestamp=EXECUTION.replace(tzinfo=None))
    day = date(2027, 3, 28)
    result = resolve(replace(rule("same_day"), delivery_profile=PROFILE), SpotDates(trade_date=day))
    assert result.is_resolved, result.unresolved
    assert result.dates.delivery_completion - result.dates.delivery_commencement == timedelta(hours=23)


def test_backdated_amendment_and_version_pin():
    original = replace(rule("same_day"), published_at=EXECUTION - timedelta(days=2))
    amended = replace(rule("next_day"), version="2", published_at=EXECUTION, recorded_at=EXECUTION + timedelta(hours=1))
    later = replace(CTX, as_of=amended.recorded_at)
    assert resolve((amended, original)).convention == original
    assert resolve((original, amended), context=later).convention == amended
    assert resolve((original, amended), context=later, version="1").convention == original
    assert not resolve((amended, original), version="2").is_resolved


def test_instrument_scope_and_dates():
    from commodex.instruments.spot import (
        CommodityReference, QuantityTerms, SpecificationReference, SpotDeliveryTerms, SpotInstrument,
        SpotPricingTerms, SpotSettlementTerms,
    )

    convention = rule("prompt", offset_days=2).for_contract("TRADE")
    milestones = replace(DATES, contract_effective_date=date(2027, 1, 9),
                         nomination_deadline=EXECUTION, actual_settlement_date=date(2027, 2, 1))
    instrument = SpotInstrument(
        instrument_id="TEST", contract_id="TRADE", commodity=CommodityReference(commodity_id="OIL"),
        specification=SpecificationReference(specification_id="EXAMPLE"), contract_type="physical",
        trade_date=FRIDAY, dates=milestones, conventions=convention,
        quantity_terms=QuantityTerms(quantity=1, unit="bbl"),
        pricing_terms=SpotPricingTerms(price_type="fixed", fixed_price=50, currency="USD"),
        delivery_terms=SpotDeliveryTerms(delivery_mechanism="pipeline"),
        settlement_terms=SpotSettlementTerms(settlement_method="physical_delivery"),
    )
    assert instrument.get_terms().effective_date == milestones.contract_effective_date
    assert instrument.get_terms().convention_references[0].version == "1"
    result = instrument.resolve_dates(CTX)
    assert result.is_resolved, result.unresolved
    assert result.dates.delivery_commencement == date(2027, 1, 10)
    assert result.dates.actual_settlement_date == milestones.actual_settlement_date
    assert milestones.delivery_commencement is None
    assert not replace(instrument, contract_id="OTHER").resolve_dates(CTX).is_resolved

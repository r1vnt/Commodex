"""Unit tests for structural Protocol interfaces and deterministic clocks in calendar.protocols."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

import commodex.core.calendar.enums as ce
import commodex.core.calendar.protocols as cp
import commodex.core.calendar.types as ct


def test_all_eighteen_protocols_are_exported_and_runtime_checkable():
    expected_names = {
        "CalendarProtocol",
        "BusinessCalendarProtocol",
        "TradingCalendarProtocol",
        "DeliveryCalendarProtocol",
        "SettlementCalendarProtocol",
        "PricingCalendarProtocol",
        "HolidayProviderProtocol",
        "SessionProviderProtocol",
        "DateRuleProtocol",
        "CalendarAdapterProtocol",
        "CalendarStoreProtocol",
        "CalendarRegistryProtocol",
        "CalendarOverrideProtocol",
        "CalendarCacheProtocol",
        "CalendarSerialiserProtocol",
        "ClockProtocol",
        "VersionResolverProtocol",
        "ReferenceDataProviderProtocol",
    }
    assert len(cp.ALL_CALENDAR_PROTOCOLS) == 18
    assert {p.__name__ for p in cp.ALL_CALENDAR_PROTOCOLS} == expected_names
    for proto in cp.ALL_CALENDAR_PROTOCOLS:
        assert getattr(proto, "_is_runtime_protocol", False) is True
        assert not isinstance(object(), proto)


def test_structural_subtyping_without_inheritance_across_domain_protocols():
    # Plain standalone classes (no base-class inheritance) satisfy the protocols structurally
    class PlainBusinessCal:
        calendar_id = "PLAIN_BIZ"
        calendar_type = ce.CalendarType.BUSINESS
        timezone = "UTC"
        version = "1.0"

        def supports_date(self, value: date) -> bool:
            return True

        def is_business_day(self, value: date) -> bool:
            return value.weekday() < 5

        def adjust(self, value: date, convention: ce.BusinessDayConvention) -> date:
            d = value
            step = -1 if convention == ce.BusinessDayConvention.PRECEDING else 1
            while not self.is_business_day(d):
                d += timedelta(days=step)
            return d

        def offset(self, value: date, days: int) -> date:
            d = value
            step = 1 if days >= 0 else -1
            rem = abs(days)
            while rem:
                d += timedelta(days=step)
                if self.is_business_day(d):
                    rem -= 1
            return d

    cal = PlainBusinessCal()
    assert isinstance(cal, cp.CalendarProtocol)
    assert isinstance(cal, cp.BusinessCalendarProtocol)

    # DateRange.business_days accepts any structural BusinessCalendarProtocol
    jan_week = ct.DateRange(date(2026, 1, 1), date(2026, 1, 8))
    assert len(jan_week.business_days(cal)) == 5

    class PlainTradingAndSessionCal:
        def is_trading_day(self, value: date) -> bool:
            return value.weekday() < 5

        def session_for_date(self, trade_date):
            return None

        def session_for_trade_date(self, trade_date):
            return None

        def sessions_in_range(self, date_range):
            return ()

        def trade_date_for_timestamp(self, timestamp):
            return None

        def session_state_at(self, timestamp):
            return ce.SessionState.CLOSED

    tcal = PlainTradingAndSessionCal()
    assert isinstance(tcal, cp.TradingCalendarProtocol)
    assert isinstance(tcal, cp.SessionProviderProtocol)

    class PlainDeliverySettlementPricingHolidayCal:
        def is_delivery_day(self, value: date) -> bool:
            return True

        def delivery_interval_for_date(self, delivery_date):
            d = (
                delivery_date.value
                if isinstance(delivery_date, ct.DeliveryDate)
                else delivery_date
            )
            s = ct.UTCTimestamp(datetime(d.year, d.month, d.day, tzinfo=UTC))
            return ct.TimeInterval(s, s + timedelta(days=1))

        def delivery_period_for_tenor(self, tenor):
            return ct.DeliveryPeriod(tenor.to_date_range())

        def is_settlement_day(self, value: date) -> bool:
            return value.weekday() < 5

        def settlement_date(
            self, anchor_date, lag_days=2, convention=ce.BusinessDayConvention.FOLLOWING
        ):
            return ct.SettlementDate(anchor_date + timedelta(days=lag_days))

        def is_pricing_day(self, value: date) -> bool:
            return value.weekday() < 5

        def fixing_dates_in_range(self, date_range):
            return tuple(
                ct.FixingDate(d)
                for d in date_range.iter_dates()
                if self.is_pricing_day(d)
            )

        def pricing_period(self, date_range, convention="all_business_days"):
            return ct.PricingPeriod(
                date_range, "PLATTS", self.fixing_dates_in_range(date_range), convention
            )

        def is_holiday(self, value: date) -> bool:
            return False

        def holiday_on(self, value: date):
            return None

        def holidays_in_range(self, date_range):
            return ()

    dsp = PlainDeliverySettlementPricingHolidayCal()
    assert isinstance(dsp, cp.DeliveryCalendarProtocol)
    assert isinstance(dsp, cp.SettlementCalendarProtocol)
    assert isinstance(dsp, cp.PricingCalendarProtocol)
    assert isinstance(dsp, cp.HolidayProviderProtocol)


def test_infrastructure_protocols_and_deterministic_clock_behaviour():
    class PlainInfra:
        source_name = "mock_feed"
        format_name = "json"

        def evaluate(self, anchor, calendar=None):
            return anchor if isinstance(anchor, date) else date(2026, 1, 1)

        def list_external_ids(self):
            return ("XNYM",)

        def to_calendar_definition(self, external_id, *, valid_range=None):
            raise NotImplementedError

        def save(self, definition):
            pass

        def load(self, calendar_id, *, version=None):
            raise KeyError(calendar_id)

        def list_versions(self, calendar_id):
            return ()

        def exists(self, calendar_id, *, version=None):
            return False

        def register(self, calendar, *, overwrite=False):
            pass

        def get(self, calendar_id, *, version=None, as_of=None):
            raise KeyError(calendar_id)

        def contains(self, calendar_id):
            return False

        def calendar_ids(self):
            return ()

        def overrides_in_range(self, calendar_id, date_range, *, as_of=None):
            return ()

        def apply_overrides(self, definition, overrides):
            return definition

        def get_cached(self, key):
            return None

        def set_cached(self, key, value):
            pass

        def invalidate(self, calendar_id=None):
            pass

        def serialise(self, definition):
            return "{}"

        def deserialise(self, payload):
            raise NotImplementedError

        def resolve_version(
            self, calendar_id, *, as_of=None, policy=ce.CalculationPolicy.STRICT
        ):
            return ct.CalendarVersion(
                calendar_id=calendar_id,
                version_id="2026.1",
                effective_from=date(2026, 1, 1),
                effective_to=None,
                published_at=None,
                recorded_at=datetime(2026, 1, 1, tzinfo=UTC),
                superseded_at=None,
                status=ce.CalendarStatus.CONFIRMED,
                content_hash="0" * 64,
            )

        def resolve_snapshot(self, calendar_id, *, as_of):
            raise KeyError(calendar_id)

        def load_resource(self, category, identifier, *, version=None):
            return {}

        def list_resources(self, category):
            return ()

        def manifest_checksum(self, category):
            return "0" * 64

    infra = PlainInfra()
    for proto in (
        cp.DateRuleProtocol,
        cp.CalendarAdapterProtocol,
        cp.CalendarStoreProtocol,
        cp.CalendarRegistryProtocol,
        cp.CalendarOverrideProtocol,
        cp.CalendarCacheProtocol,
        cp.CalendarSerialiserProtocol,
        cp.VersionResolverProtocol,
        cp.ReferenceDataProviderProtocol,
    ):
        assert isinstance(infra, proto)

    # FixedClock: deterministic across international date line without host OS timezone coupling
    fixed = cp.FixedClock("2026-12-31T23:30:00Z")
    assert isinstance(fixed, cp.ClockProtocol)
    assert fixed.now_utc() == ct.UTCTimestamp.from_iso("2026-12-31T23:30:00Z")
    assert fixed.today_in("America/New_York") == date(2026, 12, 31)
    assert fixed.today_in("Asia/Singapore") == date(2027, 1, 1)

    sys_clock = cp.SystemUTCClock()
    assert isinstance(sys_clock, cp.ClockProtocol)
    assert sys_clock.now_utc().value.tzinfo == UTC
    assert isinstance(sys_clock.today_in("Europe/London"), date)

    with pytest.raises(TypeError):
        cp.FixedClock(12345)  # type: ignore[arg-type]

"""Actual installed backend contracts; neither backend certifies exchange rules.

Minimal installations skip these optional comparisons. CI's [all] environment
executes them; independent primary-source fixtures remain separate evidence.
"""

from datetime import date

import pytest

from commodex.core.calendar.adapters import (
    import_exchange_calendar,
    import_holidays_calendar,
    import_pmc_calendar,
)
from commodex.core.calendar.enums import VerificationStatus


def test_actual_exchange_calendars_import_keeps_half_open_coverage():
    pytest.importorskip("exchange_calendars")
    result = import_exchange_calendar("XNYS", date(2027, 1, 1), date(2027, 2, 1))
    assert date(2027, 1, 1) not in result.open_dates
    assert date(2027, 1, 18) not in result.open_dates
    assert date(2027, 1, 4) in result.open_dates
    assert date(2027, 2, 1) not in result.open_dates
    assert result.calendar.is_business_day(date(2027, 1, 4))
    assert result.provenance.verification_status == VerificationStatus.UNVERIFIED


def test_actual_pmc_import_retains_special_close_in_absolute_time():
    pytest.importorskip("pandas_market_calendars")
    result = import_pmc_calendar("NYSE", date(2027, 11, 25), date(2027, 11, 30))
    assert date(2027, 11, 25) not in result.open_dates
    shortened = next(
        iv
        for iv in result.session_intervals
        if iv.start.value.date() == date(2027, 11, 26)
    )
    assert shortened.duration_hours() == 3.5
    assert shortened.end.value.hour == 18
    assert result.provenance.verification_status == VerificationStatus.UNVERIFIED


def test_actual_holidays_import_keeps_country_holiday_eligibility_separate():
    pytest.importorskip("holidays")
    definition = import_holidays_calendar("US", [2027])
    assert date(2027, 1, 18) in definition.holidays
    assert not definition.is_business_day(date(2027, 1, 18))
    assert definition.is_business_day(date(2027, 1, 4))

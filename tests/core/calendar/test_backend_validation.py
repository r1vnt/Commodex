"""Optional backend boundaries reject corrupt data and retain explicit eligibility."""

from datetime import UTC, date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from commodex.core.calendar.adapters import (
    import_exchange_calendar,
    import_holidays_calendar,
    import_pmc_calendar,
)
from commodex.core.calendar.exceptions import BackendDataError, DateOutOfRangeError

START = date(2027, 1, 1)
END = date(2027, 1, 8)


def exchange(values, **metadata):
    return SimpleNamespace(
        get_calendar=lambda name: SimpleNamespace(
            sessions_in_range=lambda *args: values, **metadata
        )
    )


def pmc(rows, **metadata):
    table = SimpleNamespace(iterrows=lambda: iter(rows))
    return SimpleNamespace(
        get_calendar=lambda name: SimpleNamespace(
            schedule=lambda **kwargs: table, **metadata
        )
    )


def row(day=2, opening=9, closing=17, **changes):
    return {
        "market_open": datetime(2027, 1, day, opening, tzinfo=UTC),
        "market_close": datetime(2027, 1, day, closing, tzinfo=UTC),
        **changes,
    }


@pytest.mark.parametrize(
    "values",
    [
        [date(2026, 12, 31)],
        [END],
        [START, START],
        [date(2027, 1, 3), START],
        ["2027-01-01junk"],
        [datetime(2027, 1, 1, 12)],
        [datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=1)))],
        None,
        "2027-01-01",
    ],
)
def test_exchange_rejects_invalid_backend_date_responses(values):
    with pytest.raises(BackendDataError):
        import_exchange_calendar("SYNTHETIC", START, END, backend=exchange(values))


def test_explicit_weekend_sessions_and_half_open_coverage_are_preserved():
    days = (date(2027, 1, 2), date(2027, 1, 3), date(2027, 1, 4))
    ec = import_exchange_calendar("SYNTHETIC", START, END, backend=exchange(days))
    pc = import_pmc_calendar(
        "SYNTHETIC", START, END, backend=pmc([(d, row(d.day)) for d in days])
    )
    for result in (ec, pc):
        assert result.calendar.is_business_day(date(2027, 1, 2))
        assert result.calendar.is_business_day(date(2027, 1, 3))
        assert not result.calendar.is_business_day(date(2027, 1, 1))
        with pytest.raises(DateOutOfRangeError):
            result.calendar.is_business_day(END)


@pytest.mark.parametrize(
    "metadata",
    [
        {"tz": "INVALID/TIMEZONE"},
        {"first_session": date(2027, 1, 2)},
        {"last_session": date(2027, 1, 6)},
    ],
)
@pytest.mark.parametrize("kind", ["ec", "pmc"])
def test_declared_backend_timezone_and_coverage_are_checked(metadata, kind):
    with pytest.raises(BackendDataError):
        if kind == "ec":
            import_exchange_calendar(
                "SYNTHETIC", START, END, backend=exchange([START], **metadata)
            )
        else:
            import_pmc_calendar(
                "SYNTHETIC", START, END, backend=pmc([(START, row(1))], **metadata)
            )


@pytest.mark.parametrize(
    "rows",
    [
        [(date(2027, 1, 2), {})],
        [(date(2027, 1, 2), row(market_open=datetime(2027, 1, 2, 9)))],
        [(date(2027, 1, 2), row(closing=9))],
        [(date(2027, 1, 2), row(closing=8))],
        [(date(2027, 1, 2), row(break_start=datetime(2027, 1, 2, 12, tzinfo=UTC)))],
        [
            (
                date(2027, 1, 2),
                row(
                    break_start=datetime(2027, 1, 2, 8, tzinfo=UTC),
                    break_end=datetime(2027, 1, 2, 10, tzinfo=UTC),
                ),
            )
        ],
        [(date(2027, 1, 2), row(3))],
        [(END, row())],
        [(date(2027, 1, 2), row()), (date(2027, 1, 2), row())],
    ],
)
def test_pmc_rejects_missing_unaware_or_invalid_sessions_and_breaks(rows):
    with pytest.raises(BackendDataError):
        import_pmc_calendar("SYNTHETIC", START, END, backend=pmc(rows))


def test_backend_errors_keep_their_original_cause_and_bad_tables_reject():
    failure = RuntimeError("backend internal failure")

    def broken(name):
        raise failure

    with pytest.raises(BackendDataError) as error:
        import_exchange_calendar(
            "SYNTHETIC", START, END, backend=SimpleNamespace(get_calendar=broken)
        )
    assert error.value.__cause__ is failure
    with pytest.raises(BackendDataError):
        import_pmc_calendar(
            "SYNTHETIC",
            START,
            END,
            backend=SimpleNamespace(
                get_calendar=lambda name: SimpleNamespace(
                    schedule=lambda **kwargs: object()
                )
            ),
        )


@pytest.mark.parametrize("years", [[], [True], [2027, 2029], [2027, 2027], [0]])
def test_holiday_years_require_explicit_contiguous_supported_coverage(years):
    with pytest.raises(BackendDataError):
        import_holidays_calendar("SYNTHETIC", years, backend=object())


def test_holidays_bounds_validate_dates_and_preserve_declared_weekends():
    class Dates(dict):
        weekend = frozenset((4, 5))
        weekend_workdays = frozenset((date(2027, 1, 2),))
        years = frozenset((2027,))

    backend = SimpleNamespace(
        country_holidays=lambda *args, **kwargs: Dates(
            {START: "Holiday", date(2026, 12, 31): "Adjacent observed"}
        )
    )
    result = import_holidays_calendar("SYNTHETIC", [2027], backend=backend)
    assert result.valid_from == START and result.valid_to == date(2027, 12, 31)
    assert result.is_business_day(date(2027, 1, 2))
    assert result.is_business_day(date(2027, 1, 3))
    assert not result.is_business_day(date(2027, 1, 8))
    with pytest.raises(DateOutOfRangeError):
        result.is_business_day(date(2028, 1, 1))
    for response in (
        [START],
        {"2027-01-01": "bad date"},
        {datetime(2027, 1, 1): "bad type"},
    ):
        with pytest.raises(BackendDataError):
            import_holidays_calendar(
                "SYNTHETIC",
                [2027],
                backend=SimpleNamespace(
                    country_holidays=lambda *args, response=response, **kwargs: response
                ),
            )

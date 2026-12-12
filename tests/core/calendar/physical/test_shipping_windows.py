from datetime import date, timedelta

import pytest

from commodex.core.calendar.periods.exceptions import IncompatiblePeriodError
from commodex.core.calendar.physical.gas_days import create_gas_convention
from commodex.core.calendar.physical.shipping_windows import (
    resolve_shipping_window,
    shipping_day_count,
    shipping_window,
)


def test_laycan_inclusive_end_is_converted_once_to_half_open_bound(
    physical_metadata, physical_context
):
    from datetime import time

    convention = create_gas_convention(
        "SYNTHETIC.PORT",
        timezone="Europe/London",
        start_time=time(),
        system_id="PORT",
        **physical_metadata,
    )
    window = shipping_window(
        "LAYCAN",
        kind="laycan",
        terminal_id="PORT",
        start_date=date(2027, 3, 27),
        end_date=date(2027, 3, 28),
        include_end=True,
        convention=convention,
        **physical_metadata,
    )
    result = resolve_shipping_window(
        window, terminal_id="PORT", context=physical_context
    )
    assert result.end - result.start == timedelta(hours=47)
    with pytest.raises(IncompatiblePeriodError):
        resolve_shipping_window(window, terminal_id="OTHER", context=physical_context)
    assert (
        shipping_day_count(
            date(2027, 3, 27), date(2027, 3, 28), basis="calendar", include_end=True
        )
        == 2
    )


def test_shipping_rejects_implicit_day_count_basis():
    with pytest.raises(ValueError):
        shipping_day_count(date(2027, 1, 1), date(2027, 1, 5), basis="business")
    with pytest.raises(ValueError):
        shipping_day_count(date(2027, 1, 1), date(2027, 1, 5), basis="laytime")

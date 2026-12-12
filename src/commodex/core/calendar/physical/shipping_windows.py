"""Laycan, loading and discharge windows with explicit terminal-local endpoints."""

from datetime import date, timedelta

from ..periods.exceptions import IncompatiblePeriodError
from ..tenors import CustomTenor
from .windows import PhysicalWindow, resolve_window


def shipping_window(
    window_id,
    *,
    kind,
    terminal_id,
    start_date,
    end_date,
    convention,
    include_end=False,
    **metadata,
):
    if kind not in ("laycan", "loading", "discharge"):
        raise ValueError("Unknown shipping operation.")
    if (
        type(start_date) is not date
        or type(end_date) is not date
        or type(include_end) is not bool
    ):
        raise TypeError("Shipping dates and endpoint policy must be explicit.")
    if start_date > end_date:
        raise ValueError("Shipping window dates are reversed.")
    exclusive = end_date + timedelta(days=1) if include_end else end_date
    return PhysicalWindow(
        window_id,
        kind,
        terminal_id,
        CustomTenor(start_date, exclusive),
        convention,
        **metadata,
    )


def resolve_shipping_window(window, *, terminal_id, context):
    return resolve_window(
        window,
        context=context,
        scope_id=terminal_id,
        kinds=("laycan", "loading", "discharge"),
    )


def shipping_day_count(
    start,
    end,
    *,
    basis,
    calendar=None,
    include_start=True,
    include_end=False,
    as_of=None,
):
    if basis == "calendar":
        from ..counting import count_calendar_days

        return count_calendar_days(
            start, end, include_start=include_start, include_end=include_end
        )
    if basis == "business":
        if calendar is None:
            raise ValueError(
                "Contractual business-day counts require an explicit terminal calendar."
            )
        from ..business_days import business_days_between

        return business_days_between(
            start,
            end,
            calendar,
            include_start=include_start,
            include_end=include_end,
            as_of=as_of,
        )
    raise ValueError(
        "Specify calendar or business day counting; laytime is a separate contractual calculation."
    )


def terminal_deadline(window, rule, *, terminal_id, context):
    from .nominations import resolve_nomination_deadline

    if rule.kind != "terminal_deadline":
        raise IncompatiblePeriodError("Select a terminal deadline rule.")
    period = resolve_shipping_window(window, terminal_id=terminal_id, context=context)
    return resolve_nomination_deadline(period, rule, window.convention, context=context)

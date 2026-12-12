"""Production months and operating windows with explicit maintenance exclusions."""

from .windows import PhysicalWindow, resolve_window


def production_period(window_id, *, facility_id, tenor, convention, **metadata):
    return PhysicalWindow(
        window_id, "production", facility_id, tenor, convention, **metadata
    )


def resolve_production_period(window, *, facility_id, context):
    from dataclasses import replace

    from ..periods.enums import PeriodPurpose

    return replace(
        resolve_window(
            window, context=context, scope_id=facility_id, kinds=("production",)
        ),
        purpose=PeriodPurpose.PRODUCTION,
    )

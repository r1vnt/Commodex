"""Gas-system clocks are independent of midnight and exchange trading sessions."""

from datetime import time, timedelta

from ..periods.exceptions import IncompatiblePeriodError, IncompatibleResolutionError
from ..periods.types import PricingPeriodProfile
from ..tenors import DailyTenor, GasYear, Season, YearMonth, YearQuarter
from .common import DeliveryConvention, build_delivery_schedule, resolve_physical_period


def create_gas_convention(
    convention_id,
    *,
    timezone,
    start_time,
    system_id,
    published_at,
    recorded_at,
    effective_from,
    version="1",
    day_label="start",
    week_start=0,
    seasons=(),
    operational_years=(),
    provenance=(),
    **policies,
):
    profile = PricingPeriodProfile(
        convention_id,
        timezone,
        day_boundary=start_time,
        day_label=day_label,
        week_start=week_start,
        seasons=tuple(seasons),
        operational_years=tuple(operational_years),
        published_at=published_at,
        recorded_at=recorded_at,
        effective_from=effective_from,
        version=version,
        provenance=provenance,
        default_weighting_method="delivery_hours",
        **policies,
    )
    return DeliveryConvention(convention_id, profile, "gas", system_id=system_id)


def european_gas_convention(**metadata):
    """EU harmonised boundary: 06:00 Brussels, hence 05/04 UTC winter/summer.

    Reference: Regulation (EU) 2017/459 Article 3(16). This factory specifies
    the day clock only; seasons, annual labels and nominations remain explicit.
    """
    return create_gas_convention(
        "GAS.EU.HARMONISED",
        timezone="Europe/Brussels",
        start_time=time(6),
        system_id="EU.HARMONISED",
        **metadata,
    )


def uk_gas_convention(**metadata):
    """GB boundary: 05:00 London (2015/953); no exchange-session assumption."""
    return create_gas_convention(
        "GAS.GB",
        timezone="Europe/London",
        start_time=time(5),
        system_id="GB",
        **metadata,
    )


def north_american_gas_convention(pipeline_id, *, timezone, start_time, **metadata):
    return create_gas_convention(
        f"GAS.NA.{pipeline_id}",
        timezone=timezone,
        start_time=start_time,
        system_id=pipeline_id,
        **metadata,
    )


def resolve_gas_period(value, convention, *, context):
    if convention.kind != "gas":
        raise IncompatiblePeriodError("Select a gas-system convention.")
    return resolve_physical_period(value, convention, context=context)


def gas_day(delivery_date, convention, *, context):
    return resolve_gas_period(DailyTenor(delivery_date), convention, context=context)


def gas_month(year, month, convention, *, context):
    return resolve_gas_period(YearMonth(year, month), convention, context=context)


def gas_quarter(year, quarter, convention, *, context):
    return resolve_gas_period(YearQuarter(year, quarter), convention, context=context)


def gas_season(year, name, convention, *, context):
    definitions = [
        d
        for d in convention.profile.seasons
        if d.name.upper() == name.upper() or d.season_id.upper() == name.upper()
    ]
    if len(definitions) != 1:
        raise IncompatiblePeriodError(
            "Gas seasons require one explicit system-specific seasonal definition."
        )
    return resolve_gas_period(
        Season(year, name, definitions[0]), convention, context=context
    )


def gas_year(year, convention, *, context):
    return resolve_gas_period(GasYear(year), convention, context=context)


def gas_week(delivery_date, convention, *, context):
    from ..calendar_days import start_of_week
    from ..tenors import CustomTenor

    start = start_of_week(delivery_date, week_start=convention.profile.week_start)
    return resolve_gas_period(
        CustomTenor(start, start + timedelta(days=7)), convention, context=context
    )


def gas_balancing_periods(value, convention, *, context, resolution, **options):
    """System-defined balancing granularity; elapsed slots retain short/long days."""
    if convention.kind != "gas":
        raise IncompatiblePeriodError("Select a gas-system convention.")
    return build_delivery_schedule(
        value, convention, context=context, resolution=resolution, **options
    )


def delivered_gas_quantity(
    period, *, rate=None, quantity_per_day=None, target_unit=None
):
    """Exactly one basis: constant elapsed flow, or a fixed quantity per gas label."""
    from .load_profiles import allocate_daily_quantity, integrate_constant_rate

    if (rate is None) == (quantity_per_day is None):
        raise IncompatibleResolutionError(
            "Choose rate or quantity_per_day, exclusively."
        )
    if rate is not None:
        return integrate_constant_rate(period, rate, target_unit=target_unit)
    return allocate_daily_quantity(period, quantity_per_day, target_unit=target_unit)

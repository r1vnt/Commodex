"""Physical commodity delivery calendars built on shared temporal primitives."""

from importlib import import_module

_EXPORTS = {
    "common": (
        "DeliveryConvention",
        "DeliveryInterval",
        "DeliverySchedule",
        "build_delivery_schedule",
        "iter_delivery_intervals",
        "resolve_physical_period",
    ),
    "gas_days": (
        "create_gas_convention",
        "european_gas_convention",
        "uk_gas_convention",
        "north_american_gas_convention",
        "gas_day",
        "gas_week",
        "gas_month",
        "gas_quarter",
        "gas_season",
        "gas_year",
        "gas_balancing_periods",
        "resolve_gas_period",
        "delivered_gas_quantity",
    ),
    "power_delivery": (
        "create_power_convention",
        "gb_settlement_convention",
        "example_peakload_convention",
        "resolve_power_delivery",
        "load_product",
        "with_load_product",
        "offpeak_complement",
        "hourly_delivery",
        "half_hourly_delivery",
        "quarter_hourly_delivery",
        "delivered_energy",
    ),
    "load_profiles": (
        "ProfilePoint",
        "LoadProfile",
        "ProfileQuantity",
        "AppliedLoadProfile",
        "apply_load_profile",
        "integrate_constant_rate",
        "allocate_daily_quantity",
        "profile_from_local_times",
    ),
    "nominations": (
        "NominationRule",
        "NominationDeadline",
        "resolve_nomination_deadline",
        "nomination_schedule",
        "renomination_deadlines",
    ),
    "windows": ("PhysicalWindow",),
    "shipping_windows": (
        "shipping_window",
        "resolve_shipping_window",
        "shipping_day_count",
        "terminal_deadline",
    ),
    "agricultural_seasons": ("agricultural_season", "resolve_agricultural_season"),
    "compliance_periods": (
        "ComplianceCalendar",
        "ComplianceSchedule",
        "resolve_compliance_calendar",
    ),
    "storage_periods": ("storage_period", "resolve_storage_period"),
    "production_periods": ("production_period", "resolve_production_period"),
}
__all__ = tuple(name for names in _EXPORTS.values() for name in names)


def __getattr__(name):
    for module, names in _EXPORTS.items():
        if name in names:
            value = getattr(import_module("." + module, __name__), name)
            globals()[name] = value
            return value
    raise AttributeError(name)


def __dir__():
    return sorted(set(globals()) | set(__all__))

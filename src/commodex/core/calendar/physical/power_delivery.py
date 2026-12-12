"""Physical power products select UTC settlement intervals using local masks."""

from dataclasses import replace
from datetime import time, timedelta

from ..periods.exceptions import IncompatiblePeriodError
from ..periods.types import DeliveryProfile, PricingPeriodProfile
from .common import DeliveryConvention, build_delivery_schedule


def create_power_convention(
    convention_id,
    *,
    timezone,
    published_at,
    recorded_at,
    effective_from,
    resolution=timedelta(minutes=30),
    product=None,
    version="1",
    provenance=(),
    **policies,
):
    profile = PricingPeriodProfile(
        convention_id,
        timezone,
        published_at=published_at,
        recorded_at=recorded_at,
        effective_from=effective_from,
        version=version,
        delivery_profile=product,
        provenance=provenance,
        default_weighting_method="delivery_hours",
        **policies,
    )
    return DeliveryConvention(convention_id, profile, "power", resolution)


def gb_settlement_convention(**metadata):
    """GB midnight-to-midnight half hours; Elexon BSC settlement-day clock."""
    return create_power_convention(
        "POWER.GB.SETTLEMENT", timezone="Europe/London", **metadata
    )


def example_peakload_convention(*, timezone, **metadata):
    """Named modelling example, not an official exchange or network product."""
    product = load_product(
        "EXAMPLE.MON_FRI_08_20",
        kind="peakload",
        weekdays=(0, 1, 2, 3, 4),
        time_windows=((time(8), time(20)),),
    )
    return create_power_convention(
        "EXAMPLE.MON_FRI_08_20",
        timezone=timezone,
        product=product,
        verification_status="synthetic",
        **metadata,
    )


def power_delivery(value, convention, *, context, **options):
    if convention.kind != "power":
        raise IncompatiblePeriodError("Select a power delivery convention.")
    return build_delivery_schedule(value, convention, context=context, **options)


resolve_power_delivery = power_delivery


def load_product(
    product_id,
    *,
    kind,
    weekdays,
    time_windows=(),
    eligibility="all",
    calendar_id=None,
    **metadata,
):
    """No global peak weekdays, clock windows or holiday exclusions are implied."""
    if kind == "on_peak":
        kind = "peakload"
    return DeliveryProfile(
        product_id,
        kind=kind,
        weekdays=tuple(weekdays),
        time_windows=tuple(time_windows),
        eligibility=eligibility,
        calendar_id=calendar_id,
        **metadata,
    )


def with_load_product(convention, product):
    return replace(
        convention, profile=replace(convention.profile, delivery_profile=product)
    )


def offpeak_complement(convention, peak_product):
    """Complement this explicitly selected peak mask over the full baseload day."""
    if peak_product.kind != "peakload":
        raise IncompatiblePeriodError(
            "Off-peak complement requires a specific peak product."
        )
    return with_load_product(
        convention,
        replace(
            peak_product,
            profile_id=peak_product.profile_id + ".COMPLEMENT",
            kind="offpeak",
        ),
    )


def hourly_delivery(value, convention, **options):
    return power_delivery(value, convention, resolution=timedelta(hours=1), **options)


def half_hourly_delivery(value, convention, **options):
    return power_delivery(
        value, convention, resolution=timedelta(minutes=30), **options
    )


def quarter_hourly_delivery(value, convention, **options):
    return power_delivery(
        value, convention, resolution=timedelta(minutes=15), **options
    )


def delivered_energy(schedule, power, *, target_unit="MWh_e"):
    # The electrical dimensional family is checked by the existing units registry.
    from ...units.registry import validate_registry_quantity
    from .load_profiles import integrate_constant_rate

    validate_registry_quantity(power, allow_unit=False)
    power.to("MW_e")
    return integrate_constant_rate(schedule, power, target_unit=target_unit)

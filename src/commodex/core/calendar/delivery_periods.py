"""Delivery schedules and period helpers shared cleanly with core/units via duration/interval data."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

from .intervals import IntervalSet
from .lifecycle.types import content_hash, instant
from .periods.arithmetic import get_elapsed_period, get_remaining_period
from .periods.decomposition import iter_decompose_period
from .periods.enums import PeriodPurpose, WeightingMethod
from .periods.exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
    InvalidPricingPeriodError,
    MissingPeriodContextError,
)
from .periods.profiles import (
    construct_delivery_intervals,
    operational_boundary,
    operational_day,
)
from .periods.registry import get_pricing_period_profile
from .periods.resolution import resolve_pricing_period
from .periods.types import (
    DeliveryProfile,
    PricingPeriod,
    PricingPeriodContext,
    PricingPeriodProfile,
)
from .periods.weights.base import calculate_period_weight
from .types import CalendarProvenance, TimeInterval, UTCTimestamp

_EPOCH_UTC = UTCTimestamp(datetime(1970, 1, 1, 0, 0, tzinfo=UTC))


def list_delivery_conventions():
    """Names of built-in research models; these are not verified market definitions."""
    return tuple(sorted(_SYNTHETIC_CONVENTIONS))


_SYNTHETIC_CONVENTIONS: dict[str, dict[str, Any]] = {
    "UK_POWER": {
        "timezone": "Europe/London",
        "day_boundary": time(0, 0),
        "commodity_id": "POWER",
        "peak_windows": ((time(7, 0), time(19, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
    "UK_GAS": {
        "timezone": "Europe/London",
        "day_boundary": time(5, 0),
        "commodity_id": "NATURAL_GAS",
        "peak_windows": ((time(7, 0), time(19, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
    "EUROPEAN_POWER": {
        "timezone": "Europe/Berlin",
        "day_boundary": time(0, 0),
        "commodity_id": "POWER",
        "peak_windows": ((time(8, 0), time(20, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
    "EUROPEAN_GAS": {
        "timezone": "Europe/Amsterdam",
        "day_boundary": time(6, 0),
        "commodity_id": "NATURAL_GAS",
        "peak_windows": ((time(8, 0), time(20, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
    "US_POWER": {
        "timezone": "America/New_York",
        "day_boundary": time(0, 0),
        "commodity_id": "POWER",
        "peak_windows": ((time(7, 0), time(23, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
    "US_GAS": {
        "timezone": "America/Chicago",
        "day_boundary": time(9, 0),
        "commodity_id": "NATURAL_GAS",
        "peak_windows": ((time(7, 0), time(23, 0)),),
        "peak_weekdays": (0, 1, 2, 3, 4),
    },
}


@dataclass(frozen=True, slots=True)
class DeliverySchedule:
    """Explicit inspectable delivery schedule supplying durations and intervals for downstream units."""

    schedule_id: str
    period_id: str
    product: str
    purpose: PeriodPurpose
    timezone: str
    intervals: tuple[TimeInterval, ...]
    eligible_intervals: IntervalSet
    delivery_hours: Decimal
    elapsed_seconds: Decimal
    delivery_days: int
    calendar_days: int
    charging_months: Decimal
    as_of: UTCTimestamp | None = None
    provenance: tuple[CalendarProvenance, ...] = ()
    period: PricingPeriod | None = None
    reference_timestamp: UTCTimestamp | None = None
    calendar_versions: tuple[str, ...] = ()
    timezone_version: str | None = None
    is_projected: bool = False
    convention_version: str | None = None
    delivery_profile: DeliveryProfile | None = None
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "purpose", PeriodPurpose.from_wire(self.purpose))
        object.__setattr__(self, "intervals", tuple(self.intervals))
        if not isinstance(self.eligible_intervals, IntervalSet):
            object.__setattr__(self, "eligible_intervals", IntervalSet(self.intervals))


def _convention_profile(convention: str) -> PricingPeriodProfile | str:
    key = convention.strip().upper()
    if key in _SYNTHETIC_CONVENTIONS:
        spec = _SYNTHETIC_CONVENTIONS[key]
        return PricingPeriodProfile(
            profile_id=key,
            timezone=spec["timezone"],
            day_boundary=spec["day_boundary"],
            commodity_id=spec["commodity_id"],
            monthly_resolution="calendar",
            default_weighting_method=WeightingMethod.DELIVERY_HOURS,
            published_at=_EPOCH_UTC,
            recorded_at=_EPOCH_UTC,
            verification_status="synthetic",
            delivery_profile=DeliveryProfile(
                profile_id=f"{key}.BASELOAD",
                kind="baseload",
                published_at=_EPOCH_UTC,
                recorded_at=_EPOCH_UTC,
            ),
        )
    # A registered name must use the same versioned resolver as profile=name.
    return convention


def parse_period(
    value: Any,
    *,
    convention: str | None = None,
    profile: PricingPeriodProfile | str | None = None,
    reference_timestamp: UTCTimestamp | datetime | None = None,
    as_of: UTCTimestamp | datetime | None = None,
    strict: bool = False,
    purpose: PeriodPurpose | str = PeriodPurpose.DELIVERY,
    **options,
) -> PricingPeriod:
    """Parse an absolute or convention-scoped delivery/pricing period cleanly without importing core/units."""
    if (
        profile is not None
        and convention is not None
        and (
            profile.profile_id if isinstance(profile, PricingPeriodProfile) else profile
        )
        != convention
    ):
        raise InvalidPricingPeriodError("Select one convention/profile identity.")
    if profile is None:
        if convention is not None:
            profile = _convention_profile(convention)
        elif strict:
            raise MissingPeriodContextError(
                "parse_period in strict mode requires an explicit convention or profile."
            )
        else:
            profile = PricingPeriodProfile(
                profile_id="STANDARD_UTC",
                timezone="UTC",
                monthly_resolution="calendar",
                default_weighting_method=WeightingMethod.DELIVERY_HOURS,
                published_at=_EPOCH_UTC,
                recorded_at=_EPOCH_UTC,
                verification_status="synthetic",
            )

    eff_ref = (
        reference_timestamp
        if reference_timestamp is not None
        else as_of
        if as_of is not None
        else _EPOCH_UTC
    )
    eff_as_of = as_of if as_of is not None else (eff_ref if not strict else None)
    if eff_as_of is None:
        raise MissingPeriodContextError(
            "Strict period resolution requires an explicit as_of timestamp."
        )

    if reference_timestamp is None:
        from .periods.resolution import _profile, parse_pricing_period
        from .tenors import RelativeTenor

        probe_context = PricingPeriodContext(
            eff_ref, eff_as_of, period_profile=profile, strict=False
        )
        probe_profile = _profile(
            profile,
            probe_context,
            options.get("registry"),
            instant(eff_ref).value.date(),
        )
        parsed = parse_pricing_period(
            value, context=probe_context, profile=probe_profile
        )

        def relative(tenor):
            return isinstance(tenor, RelativeTenor) or any(
                relative(child) for child in getattr(tenor, "component_tenors", ())
            )

        if relative(parsed):
            raise MissingPeriodContextError(
                "Relative tenors require reference_timestamp; as_of is an information cutoff, not a tenor anchor."
            )

    if (
        isinstance(profile, PricingPeriodProfile)
        and profile.commodity_id is not None
        and "commodity_id" not in options
    ):
        options["commodity_id"] = profile.commodity_id

    return resolve_pricing_period(
        value,
        profile=profile,
        reference_timestamp=eff_ref,
        as_of=eff_as_of,
        purpose=purpose,
        strict=strict,
        **options,
    )


def _count_labelled_days(
    intervals: IntervalSet, profile: PricingPeriodProfile | None
) -> int:
    if intervals.is_empty():
        return 0
    if profile is not None:
        days: set[date] = set()
        for iv in intervals:
            cur = operational_day(iv.start, profile)
            # Iterate day labels covering interval [start, end)
            while operational_boundary(cur, profile) < iv.end:
                days.add(cur)
                cur = cur + timedelta(days=1)
        return len(days)
    days_utc = set()
    for iv in intervals:
        cur = iv.start.value.date()
        end_d = (iv.end.value - timedelta(microseconds=1)).date()
        while cur <= end_d:
            days_utc.add(cur)
            cur = cur + timedelta(days=1)
    return len(days_utc)


def _count_charging_months(period: PricingPeriod) -> Decimal:
    """Compute exact charging months (integer if whole calendar months, else day-prorated)."""
    from calendar import monthrange

    if period.tenor is not None and type(period.tenor).__name__ == "YearQuarter":
        return Decimal(3)
    if period.tenor is not None and type(period.tenor).__name__ == "YearMonth":
        return Decimal(1)
    if period.tenor is not None and type(period.tenor).__name__ == "CalendarYear":
        return Decimal(12)
    tz = period.timezone
    s_d = period.start.to_local(tz).naive.date()
    e_d = period.end.to_local(tz).naive.date()
    if s_d.day == 1 and e_d.day == 1:
        return Decimal((e_d.year - s_d.year) * 12 + (e_d.month - s_d.month))
    total = Fraction(0)
    cur = s_d
    while cur < e_d:
        dim = monthrange(cur.year, cur.month)[1]
        next_m = date(
            cur.year + (1 if cur.month == 12 else 0),
            1 if cur.month == 12 else cur.month + 1,
            1,
        )
        seg_end = min(e_d, next_m)
        total += Fraction((seg_end - cur).days, dim)
        cur = seg_end
    with localcontext() as ctx:
        ctx.prec = 50
        return Decimal(total.numerator) / Decimal(total.denominator)


def delivery_schedule(
    period: PricingPeriod,
    *,
    product: str = "BASELOAD",
    profile: PricingPeriodProfile | DeliveryProfile | None = None,
    calendar: Any = None,
    time_windows: tuple[tuple[time, time], ...] | None = None,
    weekdays: tuple[int, ...] | None = None,
    as_of: UTCTimestamp | datetime | None = None,
    unknown_publication: str = "raise",
) -> DeliverySchedule:
    """Resolve an inspectable :class:`DeliverySchedule` exposing intervals and exact elapsed hours."""
    if not isinstance(period, PricingPeriod):
        raise TypeError("Expected PricingPeriod.")
    if as_of is not None and instant(as_of) != period.as_of:
        raise HistoricalPeriodCoverageError(
            "Rebuild the period and its dependencies to change the information cutoff."
        )
    if unknown_publication not in ("raise", "include_unpublished"):
        raise InvalidPricingPeriodError(
            "Choose an explicit eligibility-calendar publication policy."
        )
    prod_key = str(product).strip().upper()
    if not prod_key:
        raise InvalidPricingPeriodError("product must be non-empty.")
    aliases = {
        "BASE": "BASELOAD",
        "ALL": "BASELOAD",
        "GAS_DAY": "BASELOAD",
        "PEAK": "PEAKLOAD",
        "OFF_PEAK": "OFFPEAK",
        "OFF-PEAK": "OFFPEAK",
    }
    prod_key = aliases.get(prod_key, prod_key)

    base_prof = (
        profile
        if isinstance(profile, PricingPeriodProfile)
        else (
            period.profile
            or PricingPeriodProfile(
                period.profile_id,
                period.timezone,
                published_at=_EPOCH_UTC,
                recorded_at=_EPOCH_UTC,
                verification_status="synthetic",
            )
        )
    )

    explicit_profile = (
        profile
        if isinstance(profile, DeliveryProfile)
        else profile.delivery_profile
        if isinstance(profile, PricingPeriodProfile)
        else None
    )
    if prod_key not in {"BASELOAD", "PEAKLOAD", "OFFPEAK"} and explicit_profile is None:
        raise InvalidPricingPeriodError(
            "Unknown delivery product; custom products require a declared delivery profile."
        )
    if base_prof.timezone != period.timezone:
        raise IncompatiblePeriodError(
            "Resolve the period under the requested convention before changing delivery timezone."
        )
    dp = None
    extra_versions = ()
    warnings = ()
    if (
        prod_key == "BASELOAD"
        and explicit_profile is None
        and time_windows is None
        and calendar is None
        and weekdays is None
    ):
        iv_set = period.eligible_intervals
    else:
        if explicit_profile is not None:
            dp = explicit_profile
            if weekdays is not None:
                dp = replace(dp, weekdays=weekdays)
            if time_windows is not None:
                dp = replace(dp, time_windows=time_windows)
        elif prod_key in {"PEAKLOAD", "OFFPEAK"}:
            conv_spec = _SYNTHETIC_CONVENTIONS.get(base_prof.profile_id, {})
            declared = base_prof.delivery_profile
            win = (
                time_windows
                if time_windows is not None
                else conv_spec.get("peak_windows")
            )
            wds = weekdays if weekdays is not None else conv_spec.get("peak_weekdays")
            if (
                win is None
                and declared is not None
                and declared.kind in ("peakload", "offpeak")
            ):
                win = declared.time_windows
                if wds is None:
                    wds = declared.weekdays
            if not win or wds is None:
                raise MissingPeriodContextError(
                    "Peak hours require explicitly configured clock windows and eligible weekdays."
                )
            dp = DeliveryProfile(
                profile_id=f"{base_prof.profile_id}.{prod_key}",
                kind="peakload",
                weekdays=wds,
                time_windows=win,
                eligibility="business" if calendar is not None else "all",
                calendar_id=period.calendar_id,
                published_at=base_prof.published_at,
                recorded_at=base_prof.recorded_at,
            )
        else:
            dp = DeliveryProfile(
                profile_id=f"{base_prof.profile_id}.{prod_key}",
                kind="baseload",
                weekdays=weekdays if weekdays is not None else (0, 1, 2, 3, 4, 5, 6),
                time_windows=time_windows if time_windows is not None else (),
                eligibility="business" if calendar is not None else "all",
                published_at=base_prof.published_at,
                recorded_at=base_prof.recorded_at,
            )
        key = dp.calendar_id or period.calendar_id or "BUSINESS"
        calendars = {}
        if calendar is not None:
            from .historical import bind_calendar

            calendar = bind_calendar(
                calendar,
                as_of=period.as_of,
                unknown_publication=unknown_publication,
                allow_projected=period.is_projected,
            )
            calendars[key] = calendar
            dp = replace(dp, calendar_id=key, eligibility="business")
        eff_prof = replace(base_prof, delivery_profile=dp)
        ctx = PricingPeriodContext(
            reference_timestamp=period.reference_timestamp or period.as_of,
            as_of=period.as_of,
            calendar_id=key,
            calendars=calendars,
            commodity_id=period.commodity_id,
            product_id=period.product_id,
            market_id=period.market_id,
            allow_projected=period.is_projected,
            unknown_publication=unknown_publication,
            strict=False,
        )
        peak_or_custom = construct_delivery_intervals(
            period.start, period.end, eff_prof, ctx
        ).intersection(period.eligible_intervals)
        if prod_key == "OFFPEAK" and dp.kind != "offpeak":
            iv_set = period.eligible_intervals.difference(peak_or_custom)
        else:
            iv_set = peak_or_custom
        if calendar is not None:
            report = calendar.report(None)
            extra_versions = tuple(
                f"{identifier}:{version}"
                for identifier, version in report.calendar_versions
                if identifier is not None and version is not None
            )
            warnings = report.warnings

    total_us = sum(
        ((iv.end.value - iv.start.value) // timedelta(microseconds=1) for iv in iv_set),
        0,
    )
    with localcontext() as ctx:
        ctx.prec = 50
        hours_dec = Decimal(total_us) / Decimal(3_600_000_000)
        secs_dec = Decimal(total_us) / Decimal(1_000_000)

    deliv_days = _count_labelled_days(iv_set, base_prof)
    cal_days = max(
        deliv_days,
        (
            period.end.to_local(period.timezone).naive.date()
            - period.start.to_local(period.timezone).naive.date()
        ).days,
    )
    months_dec = _count_charging_months(period)

    return DeliverySchedule(
        schedule_id="DELIVERY:"
        + content_hash(
            (period.period_id, prod_key, iv_set, base_prof.version, period.as_of)
        )[:32],
        period_id=period.period_id,
        product=prod_key,
        purpose=period.purpose,
        timezone=period.timezone,
        intervals=tuple(iv_set),
        eligible_intervals=iv_set,
        delivery_hours=hours_dec,
        elapsed_seconds=secs_dec,
        delivery_days=deliv_days,
        calendar_days=cal_days,
        charging_months=months_dec,
        as_of=period.as_of,
        provenance=period.provenance,
        period=period,
        reference_timestamp=period.reference_timestamp,
        calendar_versions=tuple(sorted(set(period.calendar_versions + extra_versions))),
        timezone_version=period.timezone_version,
        is_projected=period.is_projected or bool(dp and dp.is_projected),
        convention_version=base_prof.version,
        delivery_profile=dp,
        warnings=tuple(warnings),
    )


def resolve_delivery_period(value, **options):
    return resolve_pricing_period(value, purpose=PeriodPurpose.DELIVERY, **options)


def get_period_delivery_hours(period):
    return calculate_period_weight(period, "delivery_hours").raw_weight


def get_period_elapsed_seconds(period):
    return calculate_period_weight(period, "elapsed_seconds").raw_weight


def get_period_delivery_day_count(period):
    return calculate_period_weight(period, "calendar_days").raw_weight


def get_period_peakload_hours(period):
    return calculate_period_weight(period, "peakload_hours").raw_weight


def get_period_offpeak_hours(period):
    return calculate_period_weight(period, "offpeak_hours").raw_weight


def get_period_capacity_hours(period):
    return get_period_delivery_hours(period)


def get_period_energy_weight(period, quantities, **options):
    return calculate_period_weight(period, "energy", quantities=quantities, **options)


def get_period_delivery_intervals(
    period, *, resolution=None, materialise=False, max_intervals=100000
):
    if resolution is None:
        return period.eligible_intervals
    intervals = (
        interval
        for component in iter_decompose_period(
            period, resolution=resolution, max_components=max_intervals
        )
        for interval in component.eligible_intervals
    )
    return tuple(intervals) if materialise else intervals


def get_elapsed_delivery_intervals(period, reference):
    return get_elapsed_period(period, reference).eligible_intervals


def get_remaining_delivery_intervals(period, reference):
    return get_remaining_period(period, reference).eligible_intervals


__all__ = (
    "DeliverySchedule",
    "delivery_schedule",
    "get_elapsed_delivery_intervals",
    "get_period_capacity_hours",
    "get_period_delivery_day_count",
    "get_period_delivery_hours",
    "get_period_delivery_intervals",
    "get_period_elapsed_seconds",
    "get_period_energy_weight",
    "get_period_offpeak_hours",
    "get_period_peakload_hours",
    "get_pricing_period_profile",
    "get_remaining_delivery_intervals",
    "parse_period",
    "resolve_delivery_period",
)

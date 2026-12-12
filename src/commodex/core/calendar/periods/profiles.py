"""Single implementation of operational boundaries and DST-aware delivery intervals."""

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from ..types import IntervalSet, LocalTimestamp, TimeInterval, UTCTimestamp
from .exceptions import *
from .registry import visible


def local_boundary(day, clock, profile):
    if profile.fixed_offset is not None:
        return UTCTimestamp(
            datetime.combine(day, clock).replace(tzinfo=timezone(profile.fixed_offset))
        )
    return LocalTimestamp.from_parts(day, clock, profile.timezone).to_utc(
        ambiguous=profile.ambiguous_time, nonexistent=profile.nonexistent_time
    )


def operational_boundary(label, profile):
    if profile.day_label == "end":
        label -= timedelta(days=1)
    return local_boundary(label, profile.day_boundary, profile)


def operational_day(reference, profile):
    local = (
        reference.value.astimezone(timezone(profile.fixed_offset))
        if profile.fixed_offset is not None
        else reference.to_local(profile.timezone).naive
    )
    label = local.date()
    if local.time().replace(tzinfo=None) < profile.day_boundary:
        label -= timedelta(days=1)
    if profile.day_label == "end":
        label += timedelta(days=1)
    return label


def require_profile(profile, context, *, on_date=None):
    if not visible(profile, context.as_of):
        raise MissingHistoricalProfileError(
            "Profile was not available at the requested information cutoff."
        )
    if getattr(profile, "is_projected", False) and not context.allow_projected:
        raise HistoricalPeriodCoverageError(
            "Projected period profiles require explicit permission."
        )
    if on_date is not None and (
        on_date < profile.effective_from
        or profile.effective_to is not None
        and on_date >= profile.effective_to
    ):
        raise HistoricalPeriodCoverageError(
            "Period falls outside the selected profile effective range."
        )
    for name in ("commodity_id", "product_id", "market_id"):
        declared = getattr(profile, name, None)
        requested = getattr(context, name, None)
        if declared is not None and declared != requested:
            raise IncompatiblePeriodError(
                f"Profile {name} does not match its calculation context."
            )
    if context.strict:
        from ..lifecycle.event_graphs import _verified_sources

        status = getattr(profile, "verification_status", None)
        if (
            status is not None
            and status not in ("independently_verified", "official_reference_verified")
            or not _verified_sources(profile.provenance, context.as_of)
        ):
            raise HistoricalPeriodCoverageError(
                "Strict resolution requires independently verified profile provenance."
            )


def eligible_day(label, delivery, context):
    if label.weekday() not in delivery.weekdays:
        return False
    eligibility = delivery.eligibility
    if delivery.kind == "holiday":
        eligibility = "holiday"
    if eligibility == "all":
        return True
    key = delivery.calendar_id or context.calendar_id
    calendar = context.calendars.get(key)
    if calendar is None:
        raise MissingPeriodContextError(
            "Eligibility requires an explicitly supplied versioned calendar."
        )
    if context.strict and (
        not context.calendar_versions
        or getattr(calendar, "as_of", context.as_of) != context.as_of
    ):
        raise HistoricalPeriodCoverageError(
            "Eligibility calendar needs matching historical cutoff and recorded version identity."
        )
    if eligibility == "trading":
        from ..trading_days import is_trading_day

        result = is_trading_day(label, calendar, as_of=context.as_of)
        from ..historical import HistoricalArithmeticResult

        return (
            result.value if isinstance(result, HistoricalArithmeticResult) else result
        )
    from ..business_days import is_business_day, is_holiday

    result = (
        is_holiday(label, calendar, as_of=context.as_of)
        if eligibility == "holiday"
        else is_business_day(label, calendar, as_of=context.as_of)
    )
    from ..historical import HistoricalArithmeticResult

    return result.value if isinstance(result, HistoricalArithmeticResult) else result


def construct_delivery_intervals(
    start, end, profile, context, *, delivery_profile=None, max_days=36600
):
    domain = TimeInterval(start, end)
    if domain.is_empty():
        return IntervalSet()
    delivery = delivery_profile or profile.delivery_profile
    if (
        delivery is profile.delivery_profile
        and delivery is not None
        and delivery.published_at is None
        and delivery.recorded_at is None
    ):
        # The versioned parent definition publishes its embedded child data.
        delivery = replace(
            delivery,
            published_at=profile.published_at,
            recorded_at=profile.recorded_at,
            provenance=delivery.provenance or profile.provenance,
        )
    if delivery is not None:
        first_label = operational_day(start, profile)
        last_label = operational_day(end - timedelta(microseconds=1), profile)
        if (
            first_label < delivery.effective_from
            or delivery.effective_to is not None
            and last_label >= delivery.effective_to
        ):
            raise HistoricalPeriodCoverageError(
                "Delivery profile does not cover the entire requested period; resolve effective subperiods explicitly."
            )
    if (
        delivery is None
        or delivery.kind == "baseload"
        and delivery.eligibility == "all"
        and delivery.weekdays == (0, 1, 2, 3, 4, 5, 6)
        and not delivery.time_windows
    ):
        if delivery is not None:
            require_profile(delivery, context)
        return IntervalSet((domain,))
    require_profile(delivery, context)
    if delivery.kind == "explicit":
        return delivery.explicit_intervals.intersection(domain)
    first = date.fromordinal(max(1, operational_day(start, profile).toordinal() - 1))
    last = date.fromordinal(
        min(date.max.toordinal(), operational_day(end, profile).toordinal() + 1)
    )
    if (last - first).days > max_days:
        raise UnsupportedPeriodTypeError(
            "Profile materialisation exceeds its bounded daily range."
        )
    intervals = []
    for ordinal in range(first.toordinal(), last.toordinal() + 1):
        label = date.fromordinal(ordinal)
        beginning = operational_boundary(label, profile)
        if beginning >= end:
            break
        operational = TimeInterval(
            beginning, operational_boundary(label + timedelta(days=1), profile)
        )
        if not operational.overlaps(domain):
            continue
        if (
            not delivery.effective_from <= label
            or delivery.effective_to is not None
            and label >= delivery.effective_to
        ):
            if context.strict:
                raise HistoricalPeriodCoverageError(
                    "Delivery profile changes within this period; supply versioned subperiod definitions."
                )
            continue
        if not eligible_day(label, delivery, context):
            continue
        day = label if profile.day_label == "start" else label - timedelta(days=1)
        if not delivery.time_windows:
            intervals.append(
                TimeInterval(
                    operational_boundary(label, profile),
                    operational_boundary(label + timedelta(days=1), profile),
                )
            )
        else:
            for opening, closing in delivery.time_windows:
                # Intersect the civil clock mask with the labelled operational day;
                # a 06:00 gas day can contain pieces from two civil dates.
                for displacement in (-1, 0, 1):
                    if not 1 <= day.toordinal() + displacement <= date.max.toordinal():
                        continue
                    opening_day = day + timedelta(days=displacement)
                    stop_day = (
                        opening_day + timedelta(days=1)
                        if closing < opening
                        else opening_day
                    )
                    candidate = TimeInterval(
                        local_boundary(opening_day, opening, profile),
                        local_boundary(stop_day, closing, profile),
                    )
                    if candidate.overlaps(operational):
                        intervals.append(candidate.intersection(operational))
    selected = IntervalSet(intervals).intersection(domain)
    return (
        IntervalSet((domain,)).difference(selected)
        if delivery.kind == "offpeak"
        else selected
    )

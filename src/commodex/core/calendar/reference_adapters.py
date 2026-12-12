"""Small, code-owned interpreters for versioned reference parameters."""

from dataclasses import dataclass
from datetime import date, time, timedelta

from .exceptions import HistoricalDataUnavailableError
from .reference import lookup_reference_rule
from .types import CalendarProvenance, LocalTimestamp, SessionInterval, TradingSession


@dataclass(frozen=True, slots=True)
class ReferenceCalculation:
    value: object
    resolution: object
    calendar_report: object | None = None

    @property
    def is_projected(self):
        return self.resolution.is_projected


def _keys(payload, allowed):
    if set(payload) - set(allowed):
        raise ValueError("Unknown parameters for the selected reference interpreter.")


def resolve_reference_session(
    entity_id, session_date, *, ledger=None, targets=None, **query
):
    """A close-only notice changes no other regular-session field."""
    resolution = lookup_reference_rule(
        entity_id,
        ledger=ledger,
        applicability={"session_date": session_date},
        targets={**(targets or {}), "session_date": session_date.isoformat()},
        **query,
    )
    data = resolution.value
    _keys(
        data,
        (
            "timezone",
            "open_local",
            "close_local",
            "open_day_offset",
            "close_day_offset",
            "weekdays",
            "closed",
            "execution_allowed",
            "order_entry_allowed",
            "order_cancel_allowed",
        ),
    )
    closed = data.get("closed", False)
    if type(closed) is not bool:
        raise TypeError("Closure flag must be Boolean.")
    weekdays = data.get("weekdays")
    if weekdays is None:
        raise ValueError("Session weekdays must be explicitly supplied.")
    if any(type(v) is not int or not 0 <= v <= 6 for v in weekdays):
        raise ValueError("Invalid session weekday.")
    if closed or session_date.weekday() not in weekdays:
        return ReferenceCalculation(None, resolution)
    opening = data.get("open_day_offset", 0)
    closing = data.get("close_day_offset", 0)
    if type(opening) is not int or type(closing) is not int:
        raise TypeError("Session day offsets must be integral.")
    start = LocalTimestamp.from_parts(
        session_date + timedelta(days=opening),
        time.fromisoformat(data["open_local"]),
        data["timezone"],
    ).to_utc()
    end = LocalTimestamp.from_parts(
        session_date + timedelta(days=closing),
        time.fromisoformat(data["close_local"]),
        data["timezone"],
    ).to_utc()
    record = resolution.records[-1]
    source = CalendarProvenance(
        source_id=record.source.source_id,
        source_name=record.source.issuer,
        source_url=record.source.url,
        document_title=record.source.document,
        document_section=record.source.section,
        published_at=record.public_from(),
        status="projected" if resolution.is_projected else "confirmed",
        verification_status=record.verification_status
        if record.verification_status != "source_checked"
        else "unverified",
    )
    interval = SessionInterval(
        start,
        end,
        execution_allowed=data.get("execution_allowed", True),
        order_entry_allowed=data.get("order_entry_allowed", True),
        order_cancel_allowed=data.get("order_cancel_allowed", True),
    )
    session = TradingSession(
        session_date, calendar_id=entity_id, intervals=(interval,), provenance=source
    )
    return ReferenceCalculation(session, resolution)


def calculate_reference_expiry(
    entity_id, contract_month, *, contract_id, ledger=None, calendar=None, **query
):
    """Select by contract month BEFORE calculating expiry, never by expiry itself.

    Supported data rule: fixed day of contract-relative month, adjusted using
    an explicit calendar, then a signed calendar/business-day displacement.
    A notice may replace only expiry_date for one canonical contract ID.
    """
    if type(contract_month) is not date or contract_month.day != 1:
        raise ValueError("Supply the first date of the canonical contract month.")
    resolution = lookup_reference_rule(
        entity_id,
        ledger=ledger,
        applicability={"contract_month": contract_month},
        targets={"contract_id": contract_id},
        **query,
    )
    data = resolution.value
    _keys(
        data,
        (
            "rule_type",
            "month_offset",
            "day",
            "day_offset",
            "offset_basis",
            "adjustment",
            "expiry_date",
            "calendar_id",
        ),
    )
    if "expiry_date" in data:
        return ReferenceCalculation(date.fromisoformat(data["expiry_date"]), resolution)
    if data["rule_type"] != "fixed_day_offset":
        raise ValueError(
            "Unsupported expiry rule type; no configuration executes Python."
        )
    from .calendar_days import add_months

    month_offset = data.get("month_offset", 0)
    offset = data.get("day_offset", 0)
    day = data["day"]
    if any(type(n) is not int for n in (month_offset, offset, day)):
        raise TypeError("Expiry rule offsets/day must be integers.")
    anchor = add_months(contract_month, month_offset)
    anchor = date(anchor.year, anchor.month, day)
    adjustment = data.get("adjustment", "unadjusted")
    basis = data.get("offset_basis", "calendar")
    if basis not in ("calendar", "business"):
        raise ValueError("Unknown expiry offset basis.")
    report = None
    if adjustment != "unadjusted" or basis == "business":
        if calendar is None:
            raise HistoricalDataUnavailableError(
                "An eligible-day expiry rule needs its explicit historical calendar."
            )
        from .historical import bind_calendar
        from .registry import CalendarRegistry

        context = {
            "as_of": resolution.as_of,
            "allow_projected": query.get("allow_projected", False),
        }
        if isinstance(calendar, CalendarRegistry):
            if not data.get("calendar_id"):
                raise ValueError(
                    "Registry-backed expiry needs the data-defined calendar_id."
                )
            calendar = bind_calendar(
                registry=calendar, calendar_id=data["calendar_id"], **context
            )
        else:
            calendar = bind_calendar(calendar, **context)
        from .business_days import add_business_days, adjust_business_day

        anchor = adjust_business_day(
            anchor, adjustment, calendar, as_of=resolution.as_of
        )
        result = (
            add_business_days(anchor, offset, calendar, as_of=resolution.as_of)
            if basis == "business"
            else anchor + timedelta(days=offset)
        )
        report = calendar.report(None)
        if report.is_projected:
            from dataclasses import replace

            resolution = replace(
                resolution,
                is_projected=True,
                warnings=resolution.warnings
                + ("Projected eligibility calendar affected expiry.",),
            )
    else:
        result = anchor + timedelta(days=offset)
    return ReferenceCalculation(result, resolution, report)


def resolve_reference_delivery_convention(
    entity_id, delivery_date, *, ledger=None, **query
):
    """Same ledger and public/system cutoffs for gas-day and power clocks."""
    resolution = lookup_reference_rule(
        entity_id,
        ledger=ledger,
        applicability={"delivery_date": delivery_date},
        **query,
    )
    data = resolution.value
    _keys(
        data,
        (
            "kind",
            "timezone",
            "day_boundary",
            "day_label",
            "system_id",
            "resolution_seconds",
        ),
    )
    from .periods.types import PricingPeriodProfile
    from .physical.common import DeliveryConvention

    dates = [r.valid_from for r in resolution.records]
    end_dates = [r.valid_to for r in resolution.records if r.valid_to is not None]
    if any(r.public_from() is None for r in resolution.records):
        raise HistoricalDataUnavailableError(
            "Delivery convention construction requires known publication timestamps."
        )
    profile = PricingPeriodProfile(
        entity_id,
        data["timezone"],
        day_boundary=time.fromisoformat(data["day_boundary"]),
        day_label=data.get("day_label", "start"),
        published_at=max(r.public_from() for r in resolution.records),
        recorded_at=max(r.recorded_at for r in resolution.records),
        effective_from=max(dates),
        effective_to=min(end_dates) if end_dates else None,
        version="|".join(r.record_id for r in resolution.records),
        is_projected=resolution.is_projected,
        default_weighting_method="delivery_hours",
        verification_status="unverified",
        knowledge_basis="public",
    )
    seconds = data["resolution_seconds"]
    if type(seconds) is not int or seconds <= 0:
        raise ValueError("Delivery resolution must be positive integral seconds.")
    convention = DeliveryConvention(
        entity_id,
        profile,
        data["kind"],
        timedelta(seconds=seconds),
        system_id=data.get("system_id"),
    )
    return ReferenceCalculation(convention, resolution)


def resolve_reference_fixing_schedule(
    entity_id, period, *, ledger=None, calendar=None, **query
):
    from .periods.profiles import operational_day

    resolution = lookup_reference_rule(
        entity_id,
        ledger=ledger,
        applicability={
            "assessment_date": operational_day(period.start, period.profile)
        },
        **query,
    )
    if period.as_of != resolution.as_of:
        raise HistoricalDataUnavailableError(
            "Fixing and period information cutoffs must match."
        )
    if period.end > period.start:
        last = lookup_reference_rule(
            entity_id,
            ledger=ledger,
            applicability={
                "assessment_date": operational_day(
                    period.end - timedelta(microseconds=1), period.profile
                )
            },
            **query,
        )
        if tuple(r.record_id for r in last.records) != tuple(
            r.record_id for r in resolution.records
        ):
            raise HistoricalDataUnavailableError(
                "Assessment methodology changes within this period; resolve explicit versioned subperiods."
            )
    data = resolution.value
    _keys(
        data,
        (
            "benchmark_id",
            "frequency",
            "local_times",
            "timezone",
            "publication_lag_seconds",
        ),
    )
    from dataclasses import replace

    from .periods.fixings import generate_fixing_schedule

    resolution = replace(
        resolution, is_projected=resolution.is_projected or period.is_projected
    )
    schedule = generate_fixing_schedule(
        replace(period, is_projected=resolution.is_projected),
        frequency=data["frequency"],
        benchmark_id=data["benchmark_id"],
        calendar=calendar,
        local_times=tuple(time.fromisoformat(v) for v in data["local_times"]),
        timezone=data["timezone"],
        publication_lag=timedelta(seconds=data["publication_lag_seconds"]),
    )
    return ReferenceCalculation(schedule, resolution)

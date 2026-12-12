"""Resolve through the existing prompt parser; profiles supply economic semantics."""

import re
from dataclasses import replace
from datetime import date, timedelta

from .. import tenors as t
from ..lifecycle.types import content_hash
from ..types import IntervalSet, TimeInterval, YearMonth
from .enums import PeriodPurpose, PeriodType
from .exceptions import *
from .profiles import (
    construct_delivery_intervals,
    local_boundary,
    operational_boundary,
    operational_day,
    require_profile,
)
from .registry import snapshot
from .types import (
    PricingPeriod,
    PricingPeriodContext,
    PricingPeriodProfile,
)


def parse_pricing_period(value, *, context=None, profile=None, return_result=False):
    if not isinstance(value, str):
        return value
    if not value.strip() or len(value) > 10000:
        raise InvalidPricingPeriodError("Invalid period notation length.")
    from ..prompt_codes import parse_prompt_code
    from ..prompts.enums import AnchorType, TenorClassification
    from ..prompts.year_codes import YearResolutionContext

    token = value.strip().upper()
    from ..prompts.profiles import get_notation_profile

    aliases = dict(
        get_notation_profile(
            "UNIVERSAL" if profile is None else profile.notation_profile
        ).aliases
    )
    if profile is not None:
        aliases.update(dict(profile.aliases))
    visited = set()
    while token in aliases:
        if token in visited or len(visited) >= 32:
            raise AmbiguousPricingPeriodError(
                "Circular or oversized period alias chain."
            )
        visited.add(token)
        token = aliases[token].strip().upper()
    # These are semantic period requests, not alternative month/year parsers.
    special = {
        "SPOT",
        "CASH",
        "PROMPT",
        "TOD",
        "TOM",
        "TON",
        "WD",
        "ID",
        "DA",
        "WE",
        "NWE",
        "WDAY",
        "HOL",
        "BOD",
        "BOW",
        "BOM",
        "BOQ",
        "BOH",
        "BOS",
        "BOY",
        "BOGY",
        "BALMO",
    }
    if token in special:
        if token == "BALMO":
            token = "BOM"
        return t.RelativeTenor(
            TenorClassification.CUSTOM_PERIOD,
            0,
            anchor_type=AnchorType.CALENDAR_DATE,
            symbol=token,
        )
    reference = (
        None
        if context is None
        else operational_day(context.reference_timestamp, profile)
        if profile is not None
        else context.reference_timestamp.value.date()
    )
    years = (
        None
        if reference is None
        else YearResolutionContext(reference_date=reference, as_of=context.as_of)
    )
    result = parse_prompt_code(
        token,
        profile="UNIVERSAL" if profile is None else profile.notation_profile,
        context=years,
        reference_date=reference,
        as_of=None if context is None else context.as_of,
        return_result=True,
    )
    if result.is_ambiguous:
        relative = [
            candidate
            for candidate in result.candidates
            if isinstance(candidate, t.RelativeTenor)
        ]
        if (
            re.fullmatch(r"M[+-]?\d+", token)
            and profile is not None
            and (profile.monthly_resolution is not None or token == "M0")
            and len(relative) == 1
        ):
            return relative[0]
        raise AmbiguousPricingPeriodError(
            "Pricing notation has several interpretations; supply an explicit notation/profile policy."
        )
    return result if return_result else result.tenor


def format_pricing_period(period, *, profile=None):
    tenor = period.tenor if isinstance(period, PricingPeriod) else period
    if isinstance(tenor, TimeInterval):
        if tenor.is_empty():
            return f"[{tenor.start.isoformat()},{tenor.end.isoformat()})"
        tenor = t.IntradayTenor(tenor.start, tenor.end)
    return t.format_tenor(tenor, profile=profile)


def _kind(tenor):
    names = {
        "YearMonth": "monthly",
        "YearQuarter": "quarterly",
        "YearHalf": "half_yearly",
        "CalendarYear": "annual",
        "MultiYear": "multi_year",
        "Season": "seasonal",
        "ISOWeek": "weekly",
        "WeekendTenor": "weekend",
        "DailyTenor": "daily",
        "PromptDateTenor": "daily",
        "IntradayTenor": "intraday",
        "ContractStrip": "composite",
        "GasYear": "annual",
        "CropYear": "annual",
        "MarketingYear": "annual",
        "FinancialYear": "annual",
        "WaterYear": "annual",
        "ComplianceYear": "annual",
        "VintageYear": "annual",
    }
    return PeriodType.from_wire(names.get(type(tenor).__name__, "custom"))


def _annual(definition, year):
    from calendar import monthrange

    from ..prompts.enums import YearLabelPolicy

    end_month = 12 if definition.start_month == 1 else definition.start_month - 1
    end_day = (
        monthrange(2024, end_month)[1]
        if definition.start_day == 1
        else definition.start_day - 1
    )
    if definition.start_day != 1:
        end_month = definition.start_month
    classes = {
        "gas": t.GasYear,
        "crop": t.CropYear,
        "marketing": t.MarketingYear,
        "financial": t.FinancialYear,
        "water": t.WaterYear,
        "compliance": t.ComplianceYear,
    }
    naming = (
        YearLabelPolicy.END_YEAR
        if definition.year_label_policy == "end_year"
        else YearLabelPolicy.START_YEAR
    )
    cls = classes.get(definition.year_type.value)
    if cls is not None:
        return cls(
            year,
            start_month=definition.start_month,
            start_day=definition.start_day,
            end_month=end_month,
            end_day=end_day,
            year_label_policy=naming,
        )
    start_year = (
        year - 1
        if naming == YearLabelPolicy.END_YEAR
        and (definition.start_month, definition.start_day) != (1, 1)
        else year
    )
    return t.CustomTenor(
        date(start_year, definition.start_month, definition.start_day),
        date(start_year + 1, definition.start_month, definition.start_day),
        label=f"{definition.definition_id}:{year}",
    )


def resolve_operational_year(
    year,
    definition,
    *,
    context,
    profile=None,
    purpose=PeriodPurpose.OPERATIONAL,
    **options,
):
    if isinstance(year, bool) or type(year) is not int:
        raise InvalidPricingPeriodError("Operational year label must be an integer.")
    profile = _profile(
        profile,
        context,
        options.get("registry"),
        date(year, definition.start_month, definition.start_day),
    )
    if (
        definition.timezone != profile.timezone
        or definition.start_time != profile.day_boundary
    ):
        raise IncompatiblePeriodError(
            "Operational-year clock must match its explicitly selected pricing profile."
        )
    return resolve_pricing_period(
        _annual(definition, year),
        context=context,
        profile=profile,
        purpose=purpose,
        **options,
    )


def _profile(profile, context, registry, on_date):
    selected = profile or context.period_profile
    if isinstance(selected, PricingPeriodProfile):
        return selected
    if not isinstance(selected, str):
        raise MissingPeriodContextError("Select an explicit period resolution profile.")
    records = snapshot(registry)
    try:
        return records.get_profile(selected, as_of=context.as_of, on_date=on_date)
    except MissingHistoricalProfileError:
        from .registry import visible

        available = [
            p
            for p in records.profiles
            if p.profile_id == selected and visible(p, context.as_of)
        ]
        if not available:
            raise
        available.sort(key=lambda p: (p.published_at, p.recorded_at))
        return available[
            -1
        ]  # Bootstrap only; delivery-effective selection is checked after bounds resolve.


def _operational_definition(tenor, profile):
    mapping = {
        "GasYear": "gas",
        "CropYear": "crop",
        "MarketingYear": "marketing",
        "FinancialYear": "financial",
        "WaterYear": "water",
        "ComplianceYear": "compliance",
        "VintageYear": "vintage",
    }
    kind = mapping.get(type(tenor).__name__)
    if kind is None:
        return tenor
    definitions = [d for d in profile.operational_years if d.year_type.value == kind]
    if len(definitions) != 1:
        raise MissingPeriodContextError(
            f"{kind} boundaries require a unique commodity/product-specific operational-year definition."
        )
    return _annual(definitions[0], tenor.year)


def _bounds(tenor, profile, context):
    if isinstance(tenor, TimeInterval):
        return tenor.start, tenor.end, tenor, PeriodType.INTRADAY, False
    if isinstance(tenor, t.RelativeTenor):
        return _relative(tenor, profile, context)
    if isinstance(tenor, t.ContractStrip):
        components = tuple(
            _bounds(component, profile, context) for component in tenor.component_tenors
        )
        return (
            min(c[0] for c in components),
            max(c[1] for c in components),
            tenor,
            PeriodType.COMPOSITE,
            False,
        )
    if isinstance(tenor, t.Season):
        definitions = [
            d
            for d in profile.seasons
            if d.name.upper() == tenor.season.upper()
            or d.season_id.upper() == tenor.season.upper()
        ]
        if len(definitions) != 1:
            raise MissingPeriodContextError(
                "Season boundaries must come from an explicit profile definition."
            )
        tenor = t.Season(tenor.year, tenor.season, definitions[0])
    tenor = _operational_definition(tenor, profile)
    if isinstance(tenor, t.IntradayTenor):
        interval = TimeInterval(tenor.start, tenor.end)
        return interval.start, interval.end, tenor, PeriodType.INTRADAY, False
    dates = t.tenor_to_date_range(tenor)
    return (
        operational_boundary(dates.start, profile),
        operational_boundary(dates.end, profile),
        tenor,
        _kind(tenor),
        False,
    )


def _calendar(profile, context):
    key = context.calendar_id or profile.calendar_id
    if key not in context.calendars:
        raise MissingPeriodContextError(
            "Relative eligible-date arithmetic requires an explicit calendar."
        )
    return context.calendars[key]


def _relative(tenor, profile, context):
    label = operational_day(context.reference_timestamp, profile)
    symbol = (tenor.symbol or "").upper()
    if symbol == "ID":
        if context.explicit_start is None or context.explicit_end is None:
            raise MissingPeriodContextError(
                "Intraday notation requires explicit start/end timestamps."
            )
        return (
            context.explicit_start,
            context.explicit_end,
            TimeInterval(context.explicit_start, context.explicit_end),
            PeriodType.INTRADAY,
            False,
        )
    if symbol == "BOD":
        return _balance(tenor, "day", profile, context)
    if symbol == "WD":
        end = operational_boundary(label + timedelta(days=1), profile)
        return (
            context.reference_timestamp,
            end,
            tenor,
            PeriodType.BALANCE_OF_PERIOD,
            True,
        )
    if symbol in ("SPOT", "CASH", "PROMPT"):
        if symbol == "PROMPT":
            if context.listing_policy is None or not context.contract_chain:
                raise MissingPeriodContextError(
                    "Prompt requires an explicit eligible contract chain and selection policy."
                )
            candidates = tuple(
                c
                for c in context.contract_chain
                if getattr(c, "as_of", None) is not None
                and c.as_of <= context.as_of
                and not getattr(c, "is_projected", False)
            )
            if not candidates:
                raise MissingPeriodContextError(
                    "No point-in-time eligible prompt contracts were supplied."
                )
            if context.listing_policy != "nearest":
                raise MissingPeriodContextError(
                    "Non-calendar prompt selection must be resolved by the external contract-selection provider."
                )
            candidate = min(
                candidates, key=lambda c: t.tenor_to_date_range(c.tenor).start
            )
            return _bounds(candidate.tenor, profile, context)
        policy = profile.spot_policy
        if policy is None:
            raise MissingPeriodContextError(
                "Spot/cash needs an explicit product-specific lag and eligibility policy."
            )
        if policy == "immediate":
            return (
                context.reference_timestamp,
                operational_boundary(label + timedelta(days=1), profile),
                tenor,
                PeriodType.SPOT,
                True,
            )
        if policy == "explicit":
            if context.explicit_start is None or context.explicit_end is None:
                raise MissingPeriodContextError(
                    "Explicit spot delivery window is missing."
                )
            return (
                context.explicit_start,
                context.explicit_end,
                tenor,
                PeriodType.SPOT,
                False,
            )
        if policy in ("current_delivery_day", "calendar_days"):
            target = label + timedelta(days=profile.spot_lag)
        elif policy == "next_delivery_day":
            from ..business_days import next_business_day

            target = next_business_day(
                label, _calendar(profile, context), as_of=context.as_of
            )
        elif policy in ("business_days", "trading_days"):
            if policy == "business_days":
                from ..business_days import add_business_days

                target = add_business_days(
                    label,
                    profile.spot_lag,
                    _calendar(profile, context),
                    as_of=context.as_of,
                )
            else:
                from ..trading_days import add_trading_days

                target = add_trading_days(
                    label,
                    profile.spot_lag,
                    _calendar(profile, context),
                    as_of=context.as_of,
                )
        else:
            raise MissingPeriodContextError(
                "Cutoff/nomination-dependent spot rules require an explicitly supplied delivery window."
            )
        from ..historical import HistoricalArithmeticResult

        if isinstance(target, HistoricalArithmeticResult):
            target = target.value
        return _bounds(t.DailyTenor(target), profile, context)
    if symbol in ("TOD", "TOM", "DA", "TON"):
        if symbol == "DA":
            raise MissingPeriodContextError(
                "Day-ahead must be defined by an explicit notation alias or product rule."
            )
        if symbol == "TON":
            if context.explicit_start is None or context.explicit_end is None:
                raise MissingPeriodContextError(
                    "Tomorrow-next requires an explicit product-specific delivery window or notation alias."
                )
            return (
                context.explicit_start,
                context.explicit_end,
                TimeInterval(context.explicit_start, context.explicit_end),
                PeriodType.INTRADAY,
                False,
            )
        target = label + timedelta(days=0 if symbol == "TOD" else 1)
        start, end, absolute, kind, partial = _bounds(
            t.DailyTenor(target), profile, context
        )
        return start, end, absolute, kind, partial
    if symbol in ("WE", "NWE"):
        if not profile.weekend_days:
            raise MissingPeriodContextError(
                "Weekend blocks need an explicit product-specific weekend definition."
            )
        if len(set(profile.weekend_days)) == 7:
            raise InvalidPeriodProfileError(
                "Weekend blocks need at least one intervening non-weekend date."
            )
        target = label
        if symbol == "NWE" and target.weekday() in profile.weekend_days:
            for _ in range(7):
                target += timedelta(days=1)
                if target.weekday() not in profile.weekend_days:
                    break
        for _ in range(15):
            if target.weekday() in profile.weekend_days:
                break
            target += timedelta(days=1)
        end = target + timedelta(days=1)
        for _ in range(7):
            if end.weekday() not in profile.weekend_days:
                break
            end += timedelta(days=1)
        return _bounds(t.CustomTenor(target, end, label=symbol), profile, context)
    balance = {
        "BOW": "week",
        "BOM": "month",
        "BOQ": "quarter",
        "BOH": "half_year",
        "BOS": "season",
        "BOY": "year",
        "BOGY": "gas_year",
    }
    if symbol in balance:
        return _balance(tenor, balance[symbol], profile, context)
    if symbol.startswith("M") and re.fullmatch(r"M[+-]?\d+", symbol):
        offset = tenor.offset
        if symbol != "M0" and profile.monthly_resolution is None:
            raise AmbiguousPricingPeriodError(
                "M1/M2 require an explicit calendar versus listed-contract policy."
            )
        if profile.monthly_resolution in (
            "eligible",
            "listed",
            "active",
            "most_liquid",
        ):
            if profile.monthly_resolution == "most_liquid":
                raise MissingPeriodContextError(
                    "Liquidity prompt must be selected externally with point-in-time observations."
                )
            allowed = {
                "eligible": {"valid", "eligible", "listed", "active", "tradable"},
                "listed": {"listed", "active", "tradable"},
                "active": {"active", "tradable"},
            }[profile.monthly_resolution]
            chain = tuple(
                sorted(
                    (
                        c
                        for c in context.contract_chain
                        if getattr(
                            getattr(c, "status", None),
                            "value",
                            getattr(c, "status", None),
                        )
                        in allowed
                        and getattr(c, "as_of", None) is not None
                        and c.as_of <= context.as_of
                        and t.tenor_to_date_range(c.tenor).end > label
                        and (
                            getattr(c, "first_listing_at", None) is None
                            or c.first_listing_at <= context.reference_timestamp
                        )
                        and (
                            getattr(c, "last_trade_at", None) is None
                            or context.reference_timestamp < c.last_trade_at
                        )
                    ),
                    key=lambda c: t.tenor_to_date_range(c.tenor).start,
                )
            )
            if offset < 1 or len(chain) < offset:
                raise MissingPeriodContextError(
                    "Insufficient explicit eligible contract maturities."
                )
            record = chain[offset - 1]
            if (
                getattr(record, "as_of", None) is None
                or record.as_of > context.as_of
                or getattr(record, "is_projected", False)
                and not context.allow_projected
            ):
                raise HistoricalPeriodCoverageError(
                    "Listed maturity is unknown or unavailable at the decision."
                )
            return _bounds(record.tenor, profile, context)
        return _bounds(
            t.offset_tenor(YearMonth(label.year, label.month), offset), profile, context
        )
    from ..prompts.resolution import PromptResolutionContext

    anchor = PromptResolutionContext(
        reference_timestamp=context.reference_timestamp,
        reference_date=label,
        as_of=context.as_of,
        product_id=context.product_id,
        notation_profile=profile.notation_profile,
    )
    from ..prompt_codes import resolve_prompt_code

    resolved = resolve_prompt_code(
        tenor,
        context=anchor,
        reference_date=label,
        as_of=context.as_of,
        calendar=context.calendars.get(context.calendar_id or profile.calendar_id),
    )
    if isinstance(resolved, t.RelativeTenor):
        raise PeriodResolutionError("Relative tenor remained unresolved.")
    return _bounds(resolved, profile, context)


def _balance(tenor, kind, profile, context):
    label = operational_day(context.reference_timestamp, profile)
    from ..calendar_days import (
        end_of_half_year,
        end_of_month,
        end_of_quarter,
        end_of_week,
        end_of_year,
    )

    end_functions = {
        "day": lambda d: d,
        "week": end_of_week,
        "month": end_of_month,
        "quarter": end_of_quarter,
        "half_year": end_of_half_year,
        "year": end_of_year,
    }
    if kind in end_functions:
        end_label = (
            end_functions[kind](label, week_start=profile.week_start)
            if kind == "week"
            else end_functions[kind](label)
        ) + timedelta(days=1)
    elif kind == "gas_year":
        definitions = [
            d for d in profile.operational_years if d.year_type.value == "gas"
        ]
        if len(definitions) != 1:
            raise MissingPeriodContextError(
                "Balance of gas year requires its operational-year definition."
            )
        definition = definitions[0]
        year = (
            label.year
            if (label.month, label.day)
            >= (definition.start_month, definition.start_day)
            else label.year - 1
        )
        end_label = date(year + 1, definition.start_month, definition.start_day)
    else:
        seasons = [
            t.Season(y, d.name, d)
            for d in profile.seasons
            for y in (label.year - 1, label.year, label.year + 1)
        ]
        matching = [s for s in seasons if s.to_date_range().contains(label)]
        if len(matching) != 1:
            raise AmbiguousPricingPeriodError(
                "Balance of season needs one applicable season definition."
            )
        end_label = matching[0].to_date_range().end
    policy = dict(profile.balance_policies).get(kind, profile.balance_policy)
    if policy is None:
        raise MissingPeriodContextError(
            "Balance-of-period inclusion must be explicitly configured."
        )
    if policy == "include_current":
        start = operational_boundary(label, profile)
    elif policy == "exclude_current":
        start = operational_boundary(label + timedelta(days=1), profile)
    elif policy == "remaining_intraday":
        start = context.reference_timestamp
    elif policy == "explicit":
        if context.explicit_start is None:
            raise MissingPeriodContextError("Explicit balance start is missing.")
        start = context.explicit_start
    elif policy == "cutoff":
        if profile.balance_cutoff is None:
            raise MissingPeriodContextError("Balance cutoff clock is missing.")
        cutoff = local_boundary(label, profile.balance_cutoff, profile)
        start = operational_boundary(
            label + timedelta(days=context.reference_timestamp >= cutoff), profile
        )
    else:
        raise MissingPeriodContextError(
            "Eligible-day/nomination balance policy requires an explicit authorised start boundary."
        )
    end = operational_boundary(end_label, profile)
    return min(start, end), end, tenor, PeriodType.BALANCE_OF_PERIOD, True


def resolve_pricing_period(
    value,
    *,
    context=None,
    profile=None,
    reference_timestamp=None,
    as_of=None,
    purpose=PeriodPurpose.PRICING,
    registry=None,
    commodity_id=None,
    product_id=None,
    market_id=None,
    benchmark_id=None,
    strict=True,
    allow_projected=False,
):
    purpose = PeriodPurpose.from_wire(purpose)
    registry = snapshot(registry)
    if context is None:
        if reference_timestamp is None or as_of is None:
            raise MissingPeriodContextError(
                "Period resolution requires explicit reference and information timestamps."
            )
        context = PricingPeriodContext(
            reference_timestamp,
            as_of,
            commodity_id=commodity_id,
            product_id=product_id,
            market_id=market_id,
            benchmark_id=benchmark_id,
            period_profile=profile,
            strict=strict,
            allow_projected=allow_projected,
        )
    elif any(
        v is not None
        for v in (
            reference_timestamp,
            as_of,
            commodity_id,
            product_id,
            market_id,
            benchmark_id,
        )
    ):
        raise InvalidPricingPeriodError(
            "Supply a context or individual context fields, not conflicting contexts."
        )
    if context.calendars:
        from ..historical import bind_calendar
        from ..registry import CalendarRegistry

        pinned = {}
        versions = list(context.calendar_versions)
        for key, calendar_value in context.calendars.items():
            if isinstance(calendar_value, CalendarRegistry):
                pinned[key] = bind_calendar(
                    registry=calendar_value,
                    calendar_id=key,
                    as_of=context.as_of,
                    unknown_publication=context.unknown_publication,
                    allow_projected=context.allow_projected,
                )
                versions.append(f"{key}:registry:{calendar_value.registry_hash()}")
            else:
                pinned[key] = bind_calendar(
                    calendar_value,
                    as_of=context.as_of,
                    unknown_publication=context.unknown_publication,
                    allow_projected=context.allow_projected,
                )
        context = replace(context, calendars=pinned, calendar_versions=tuple(versions))
    selected = _profile(
        profile, context, registry, context.reference_timestamp.value.date()
    )
    require_profile(selected, context)
    purpose_calendar = (
        context.delivery_calendar_id
        if purpose == PeriodPurpose.DELIVERY
        else context.pricing_calendar_id
    )
    if purpose_calendar is not None:
        context = replace(context, calendar_id=purpose_calendar)
    try:
        tenor = parse_pricing_period(value, context=context, profile=selected)
        start, end, absolute, kind, partial = _bounds(tenor, selected, context)
        label = operational_day(start, selected)
        if isinstance(profile or context.period_profile, str):
            effective = snapshot(registry).get_profile(
                selected.profile_id, as_of=context.as_of, on_date=label
            )
            if effective != selected:
                selected = effective
                require_profile(selected, context)
                tenor = parse_pricing_period(value, context=context, profile=selected)
                start, end, absolute, kind, partial = _bounds(tenor, selected, context)
                label = operational_day(start, selected)
        require_profile(selected, context, on_date=label)
        if (
            selected.effective_to is not None
            and operational_day(end - timedelta(microseconds=1), selected)
            >= selected.effective_to
        ):
            raise HistoricalPeriodCoverageError(
                "Profile changes within the nominal period; resolve versioned subperiods explicitly."
            )
        eligible = construct_delivery_intervals(start, end, selected, context)
        if isinstance(absolute, t.ContractStrip):
            component_mask = IntervalSet(
                TimeInterval(*_bounds(component, selected, context)[:2])
                for component in absolute.component_tenors
            )
            eligible = eligible.intersection(component_mask)
        if eligible.is_empty() and context.empty_policy == "raise":
            raise EmptyPricingPeriodError("Period contains no eligible intervals.")
        from ..timezones import timezone_snapshot

        zone = timezone_snapshot(selected.timezone)
        calendar_versions = set(context.calendar_versions)
        calendar_warnings = set()
        calendar_projected = False
        for calendar in context.calendars.values():
            if callable(getattr(calendar, "report", None)):
                report = calendar.report(None)
                calendar_projected |= report.is_projected
                calendar_warnings.update(report.warnings)
                calendar_versions.update(
                    f"{key}:{version}"
                    for key, version in report.calendar_versions
                    if key is not None and version is not None
                )
        info = {
            "tenor": absolute,
            "period_type": kind,
            "purpose": purpose,
            "start": start,
            "end": end,
            "eligible_intervals": eligible,
            "timezone": selected.timezone,
            "profile_id": selected.profile_id,
            "profile_version": selected.version,
            "as_of": context.as_of,
            "commodity_id": context.commodity_id,
            "product_id": context.product_id,
            "market_id": context.market_id,
            "benchmark_id": context.benchmark_id,
            "calendar_id": context.calendar_id or selected.calendar_id,
            "reference_timestamp": context.reference_timestamp,
            "is_partial": partial,
            "is_projected": selected.is_projected
            or calendar_projected
            or bool(
                selected.delivery_profile and selected.delivery_profile.is_projected
            ),
            "provenance": selected.provenance,
            "calendar_versions": tuple(sorted(calendar_versions)),
            "timezone_version": f"{zone.iana_version}:{zone.ruleset_sha256}",
            "profile": selected,
            "trace": (
                ("input", str(value)),
                ("profile", selected.profile_id, selected.version),
                (
                    "relative_policy",
                    selected.monthly_resolution,
                    selected.balance_policy,
                ),
                ("aliases", selected.aliases),
                ("calendar_assumptions", tuple(sorted(calendar_warnings))),
            ),
        }
        identity = content_hash(
            (
                selected.profile_id,
                selected.version,
                purpose,
                start,
                end,
                eligible,
                context.commodity_id,
                context.product_id,
                context.market_id,
                context.benchmark_id,
                selected.fixed_offset,
            )
        )
        identifier = f"{selected.profile_id}:{purpose}:{identity[:24]}"
        return PricingPeriod(identifier, **info)
    except OverflowError as exc:
        raise PeriodOverflowError(
            "Period arithmetic exceeded supported Gregorian bounds.", cause=exc
        ) from exc


def resolve_relative_period(value, **options):
    return resolve_pricing_period(value, **options)


def resolve_spot_period(**options):
    return resolve_pricing_period("SPOT", **options)


def resolve_prompt_period(**options):
    return resolve_pricing_period("PROMPT", **options)


def resolve_balance_of_period(kind="month", **options):
    codes = {
        "day": "BOD",
        "week": "BOW",
        "month": "BOM",
        "quarter": "BOQ",
        "half_year": "BOH",
        "season": "BOS",
        "year": "BOY",
        "gas_year": "BOGY",
    }
    if kind not in codes:
        raise UnsupportedPeriodTypeError("Unsupported balance period anchor.")
    return resolve_pricing_period(codes[kind], **options)


def resolve_season(value, **options):
    return resolve_pricing_period(value, **options)

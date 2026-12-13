"""Dynamic listing cycle and horizon projection (Section 6.3).

Supports all 10 listing horizons:
- Monthly contracts (including serial/deferred subsets)
- Quarterly contracts
- Calendar-year contracts
- Seasonal contracts
- Rolling daily horizons (delegating business days to Core Calendar)
- Rolling weekly horizons
- Irregular prompt schedules
- Underlying-linked contract availability
- Option strike availability
- Explicit external contract lists

Rule-generated contracts are ALWAYS marked ``PROJECTED`` (``is_confirmed=False``)
unless explicitly confirmed via an external exchange source.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ....core.calendar.business_days import BusinessDayCalendar, business_date_range
from ....core.calendar.prompt_codes import format_prompt_code
from ....core.calendar.types import CalendarDefinition, DateRange, YearMonth
from ...specifications.identifiers import (
    InstrumentId,
    ProductId,
    SpecificationVersion,
    VenueId,
    _text,
)
from .types import ListingHorizonKind, ListingId, ListingKind, ListingRecord, ListingStatus

__all__ = (
    "ListingHorizonRule",
    "project_listing_horizon",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ListingHorizonRule:
    """Declarative dynamic listing horizon rule for generating eligible contract series."""

    rule_id: str
    horizon_kind: ListingHorizonKind
    count: int | None = None
    eligible_months: tuple[int, ...] = ()
    listing_kind: ListingKind = ListingKind.STANDARD
    season_definitions: tuple[tuple[str, int], ...] = (("SUMMER", 4), ("WINTER", 10))
    irregular_prompts: tuple[date, ...] = ()
    strikes: tuple[Decimal, ...] = ()
    external_instrument_ids: tuple[str, ...] = ()
    external_confirmed: bool = False
    external_source_id: str | None = None
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        kind = ListingHorizonKind(self.horizon_kind)
        object.__setattr__(self, "horizon_kind", kind)
        object.__setattr__(self, "listing_kind", ListingKind(self.listing_kind))
        if self.count is not None and (isinstance(self.count, bool) or not isinstance(self.count, int) or self.count < 1):
            raise ValueError("count must be a positive integer")
        months = tuple(self.eligible_months)
        if any(isinstance(m, bool) or not isinstance(m, int) or not (1 <= m <= 12) for m in months):
            raise ValueError("eligible_months must contain month numbers 1..12")
        object.__setattr__(self, "eligible_months", months)
        object.__setattr__(self, "irregular_prompts", tuple(sorted(set(self.irregular_prompts))))
        object.__setattr__(self, "strikes", tuple(Decimal(str(s)) for s in self.strikes))
        object.__setattr__(self, "external_instrument_ids", tuple(_text(x, "external_instrument_id") for x in self.external_instrument_ids))
        if self.external_confirmed and not self.external_source_id:
            raise ValueError("external_confirmed=True requires external_source_id")


def _next_months(start_ym: YearMonth, count: int, allowed: set[int]) -> tuple[YearMonth, ...]:
    ym = start_ym
    out: list[YearMonth] = []
    while len(out) < count:
        if ym.month in allowed:
            out.append(ym)
        ym = ym.shift_months(1)
    return tuple(out)


def project_listing_horizon(
    rule: ListingHorizonRule,
    *,
    product_id: ProductId | str,
    reference_date: date,
    venue_id: VenueId | str | None = None,
    specification_version: SpecificationVersion | str | None = None,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    available_underlyings: Sequence[ListingRecord] = (),
) -> tuple[ListingRecord, ...]:
    """Project eligible contract listings under ``rule`` without falsely marking them exchange-confirmed."""
    if type(reference_date) is not date:
        raise TypeError("reference_date must be an exact civil date")
    pid = ProductId(product_id)
    vid = VenueId(venue_id) if venue_id is not None else None
    sver = SpecificationVersion(specification_version) if specification_version is not None else None
    kind = rule.horizon_kind
    start_ym = YearMonth(reference_date.year, reference_date.month)
    records: list[ListingRecord] = []

    if kind is ListingHorizonKind.MONTHLY:
        n = rule.count or 12
        allowed = set(rule.eligible_months) if rule.eligible_months else set(range(1, 13))
        for ym in _next_months(start_ym, n, allowed):
            code = format_prompt_code(ym)
            inst = InstrumentId(f"COMMODEX:{pid}:{code}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=rule.listing_kind,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    contract_month=ym,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.QUARTERLY:
        n = rule.count or 4
        allowed = set(rule.eligible_months) if rule.eligible_months else {3, 6, 9, 12}
        for ym in _next_months(start_ym, n, allowed):
            code = format_prompt_code(ym)
            inst = InstrumentId(f"COMMODEX:{pid}:Q:{code}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=rule.listing_kind,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    contract_month=ym,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.CALENDAR_YEAR:
        n = rule.count or 3
        for offset in range(n):
            yr = reference_date.year + 1 + offset
            inst = InstrumentId(f"COMMODEX:{pid}:CAL{yr}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=ListingKind.DEFERRED,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    contract_month=YearMonth(yr, 1),
                    season_label=f"CAL{yr}",
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.SEASONAL:
        n = rule.count or 4
        yr = reference_date.year
        while len(records) < n:
            for label, start_month in rule.season_definitions:
                ym = YearMonth(yr, start_month)
                if ym.start_date < reference_date:
                    continue
                season_tag = f"{label}_{yr}"
                inst = InstrumentId(f"COMMODEX:{pid}:{season_tag}")
                records.append(
                    ListingRecord(
                        listing_id=ListingId(f"LIST:{inst}"),
                        instrument_id=inst,
                        product_id=pid,
                        venue_id=vid,
                        listing_kind=rule.listing_kind,
                        status=ListingStatus.PROJECTED,
                        is_confirmed=False,
                        projected_listing_date=reference_date,
                        contract_month=ym,
                        season_label=season_tag,
                        specification_version=sver,
                    )
                )
                if len(records) >= n:
                    break
            yr += 1

    elif kind is ListingHorizonKind.ROLLING_DAILY:
        n = rule.count or 5
        if calendar is not None:
            # Generate enough business days via Core Calendar
            probe_end = reference_date + timedelta(days=max(14, n * 3))
            days = business_date_range(DateRange(reference_date, probe_end), calendar=calendar)[:n]
        else:
            days = tuple(reference_date + timedelta(days=i) for i in range(n))
        for dt in days:
            inst = InstrumentId(f"COMMODEX:{pid}:D:{dt.isoformat()}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=ListingKind.SERIAL,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    prompt_date=dt,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.ROLLING_WEEKLY:
        n = rule.count or 4
        for i in range(n):
            dt = reference_date + timedelta(weeks=i)
            inst = InstrumentId(f"COMMODEX:{pid}:W:{dt.isoformat()}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=ListingKind.SERIAL,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    prompt_date=dt,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.IRREGULAR_PROMPT:
        for dt in rule.irregular_prompts:
            inst = InstrumentId(f"COMMODEX:{pid}:IRR:{dt.isoformat()}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=ListingKind.IRREGULAR,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    prompt_date=dt,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.UNDERLYING_LINKED:
        for und in available_underlyings:
            if not und.is_confirmed or und.status in {ListingStatus.DELISTED, ListingStatus.DISCONTINUED}:
                continue
            inst = InstrumentId(f"COMMODEX:{pid}:UND:{und.instrument_id}")
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=rule.listing_kind,
                    status=ListingStatus.PROJECTED,
                    is_confirmed=False,
                    projected_listing_date=reference_date,
                    contract_month=und.contract_month,
                    underlying_instrument_id=und.instrument_id,
                    specification_version=sver,
                )
            )

    elif kind is ListingHorizonKind.OPTION_STRIKES:
        for und in available_underlyings:
            if not und.is_confirmed or und.status in {ListingStatus.DELISTED, ListingStatus.DISCONTINUED}:
                continue
            for strike in rule.strikes:
                strike_tag = str(strike).replace(".", "_")
                inst = InstrumentId(f"COMMODEX:{pid}:{und.instrument_id}:K{strike_tag}")
                records.append(
                    ListingRecord(
                        listing_id=ListingId(f"LIST:{inst}"),
                        instrument_id=inst,
                        product_id=pid,
                        venue_id=vid,
                        listing_kind=ListingKind.OPTION_STRIKE,
                        status=ListingStatus.PROJECTED,
                        is_confirmed=False,
                        projected_listing_date=reference_date,
                        contract_month=und.contract_month,
                        underlying_instrument_id=und.instrument_id,
                        strike=strike,
                        specification_version=sver,
                    )
                )

    elif kind is ListingHorizonKind.EXTERNAL_LIST:
        for ext_id in rule.external_instrument_ids:
            inst = InstrumentId(ext_id)
            records.append(
                ListingRecord(
                    listing_id=ListingId(f"LIST:{inst}"),
                    instrument_id=inst,
                    product_id=pid,
                    venue_id=vid,
                    listing_kind=ListingKind.EXTERNAL,
                    status=ListingStatus.LISTED_CONFIRMED if rule.external_confirmed else ListingStatus.PROJECTED,
                    is_confirmed=rule.external_confirmed,
                    projected_listing_date=reference_date if not rule.external_confirmed else None,
                    confirmed_listing_date=reference_date if rule.external_confirmed else None,
                    source_id=rule.external_source_id,
                    specification_version=sver,
                )
            )

    return tuple(records)

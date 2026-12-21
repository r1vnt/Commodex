"""Contract listing generation, contract chain operations, selection, and explanation."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import cmp_to_key
from typing import Any

from ..enums import CalendarStatus
from ..exceptions import (
    ContractNotListedError,
    InvalidCycleError,
    ListingHorizonExceededError,
    UnsupportedContractMonthError,
)
from ..tenors import (
    CalendarYear,
    DailyTenor,
    ISOWeek,
    Season,
    YearMonth,
    YearQuarter,
    compare_tenors,
    tenor_to_date_range,
)
from ..types import UTCTimestamp
from .base import ContractCycle, ContractListing, get_contract_cycle
from .enums import ContractSelectionPolicy, CycleType, ListingHorizonType, ListingStatus
from .listing_rules import (
    AnnualCycleRule,
    ConditionalListingRule,
    ConsecutiveDayRule,
    ConsecutiveMonthRule,
    ConsecutiveWeekRule,
    DeferredListingRule,
    DelistingRule,
    EligibleMonthRule,
    ExclusionRule,
    ExplicitListingRule,
    FixedHorizonRule,
    HybridListingRule,
    QuarterlyCycleRule,
    RollingHorizonRule,
    SeasonalCycleRule,
    SerialListingRule,
    SuspensionRule,
)

# Precomputed status/policy sets avoid rebuilding sets inside per-item loops.
_INACTIVE_STATUSES = frozenset(
    {
        ListingStatus.EXPIRED,
        ListingStatus.SUSPENDED,
        ListingStatus.DELISTED,
        ListingStatus.WITHDRAWN,
    }
)
_TRADABLE_STATUSES = frozenset({ListingStatus.ACTIVE, ListingStatus.TRADABLE})
_PROJECTED_CAL_STATUSES = frozenset(
    {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL}
)
_ACTIVE_POLICIES = frozenset(
    {
        ContractSelectionPolicy.EARLIEST_ACTIVE,
        ContractSelectionPolicy.EXCLUDE_DELIVERY_PERIOD,
        ContractSelectionPolicy.EXCLUDE_NOTICE_PERIOD,
        ContractSelectionPolicy.MINIMUM_TIME_REMAINING,
    }
)
_ROLLING_CALENDAR_HORIZONS = frozenset(
    {
        ListingHorizonType.CALENDAR_MONTHS,
        ListingHorizonType.CALENDAR_YEARS,
    }
)


def _cmp_chain_item(a: Any, b: Any) -> int:
    ta = a.tenor if isinstance(a, ContractListing) else a
    tb = b.tenor if isinstance(b, ContractListing) else b
    return compare_tenors(ta, tb)


# Hoisted cmp_to_key wrapper avoids allocating a new closure and key class per sort.
_CHAIN_SORT_KEY = cmp_to_key(_cmp_chain_item)


def _anchor_ym(start: Any, reference_date: date | None) -> YearMonth:
    if isinstance(start, YearMonth):
        return start
    if type(start) is date:
        return YearMonth.from_date(start)
    if type(start) is int:
        return YearMonth(start, 1)
    if reference_date is not None:
        return YearMonth.from_date(reference_date)
    raise InvalidCycleError(
        "Supply an explicit start YearMonth, date, year, or reference_date."
    )


def _build_month_mask(
    months: frozenset[int] | tuple[int, ...],
    exclusion_rules: tuple[Any, ...],
) -> int:
    """Compute a 12-bit eligibility mask without constructing a temporary ContractCycle."""
    excluded_all: set[int] = set()
    for ex in exclusion_rules:
        if (
            isinstance(ex, ExclusionRule)
            and ex.effective_from is None
            and ex.effective_to is None
        ):
            excluded_all.update(ex.excluded_months)
    mask = 0
    for m in months:
        if m not in excluded_all:
            mask |= 1 << (m - 1)
    return mask


def _generate_months_core(
    month_mask: int,
    exclusion_rules: tuple[Any, ...],
    anchor: YearMonth,
    target_count: int | None,
    end_ym: YearMonth | None,
    max_items: int,
) -> tuple[YearMonth, ...]:
    """Fast integer-stepped monthly generator; only allocates YearMonth on eligible months."""
    if target_count == 0:
        return ()

    # Pre-filter to ExclusionRule instances once before the loop.
    excl_rules = tuple(ex for ex in exclusion_rules if isinstance(ex, ExclusionRule))

    out: list[YearMonth] = []
    append = out.append
    ym_cls = YearMonth

    y = anchor.year
    m = anchor.month
    end_ord = (end_ym.year * 12 + end_ym.month) if end_ym is not None else None
    max_iters = max_items * 12

    if not excl_rules:
        # Fast path: no exclusion rules to check per month.
        for _ in range(max_iters):
            if end_ord is not None and (y * 12 + m) > end_ord:
                break
            if month_mask & (1 << (m - 1)):
                append(ym_cls(y, m))
                if target_count is not None and len(out) >= target_count:
                    break
            if y == 9999 and m == 12:
                break
            if m == 12:
                y += 1
                m = 1
            else:
                m += 1
    else:
        for _ in range(max_iters):
            if end_ord is not None and (y * 12 + m) > end_ord:
                break
            if month_mask & (1 << (m - 1)):
                cur = ym_cls(y, m)
                cur_start = cur.start_date
                excluded = False
                for ex in excl_rules:
                    if (
                        (cur in ex.excluded_tenors or m in ex.excluded_months)
                        and (ex.effective_from is None or cur_start >= ex.effective_from)
                        and (ex.effective_to is None or cur_start < ex.effective_to)
                    ):
                        excluded = True
                        break
                if not excluded:
                    append(cur)
                    if target_count is not None and len(out) >= target_count:
                        break
            if y == 9999 and m == 12:
                break
            if m == 12:
                y += 1
                m = 1
            else:
                m += 1

    return tuple(out)


def generate_contract_months(
    cycle: ContractCycle | str,
    start: YearMonth | date | int | None = None,
    count: int | None = None,
    *,
    end: YearMonth | date | None = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    max_items: int = 10000,
) -> tuple[YearMonth, ...]:
    """Generate eligible monthly contract maturities matching ``cycle`` (without assuming official listing)."""
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    if cyc._month_mask == 0:
        raise InvalidCycleError(
            f"ContractCycle {cyc.cycle_id!r} defines no eligible months."
        )
    anchor = _anchor_ym(start, reference_date)
    end_ym = YearMonth.from_date(end) if type(end) is date else end
    target_count = 12 if (count is None and end_ym is None) else count
    if target_count is not None and (
        type(target_count) is not int or target_count < 0 or target_count > max_items
    ):
        raise InvalidCycleError(f"count must lie in 0..{max_items}.")

    return _generate_months_core(
        cyc._month_mask,
        cyc.exclusion_rules,
        anchor,
        target_count,
        end_ym,
        max_items,
    )


def _eval_rule_tenors(
    rule: Any,
    cyc: ContractCycle,
    anchor_date: date,
    count_limit: int | None,
) -> list[Any]:
    anchor_ym = YearMonth.from_date(anchor_date)
    items: list[Any] = []
    if isinstance(rule, (ConsecutiveMonthRule, SerialListingRule)):
        start_ym = anchor_ym if rule.include_current else anchor_ym.offset(1)
        items.extend(start_ym.offset(k) for k in range(rule.count))
    elif isinstance(rule, ConsecutiveDayRule):
        base_ord = anchor_date.toordinal()
        from_ord = date.fromordinal
        items.extend(DailyTenor(from_ord(base_ord + k)) for k in range(rule.count))
    elif isinstance(rule, ConsecutiveWeekRule):
        base_w = ISOWeek.from_date(anchor_date)
        items.extend(base_w.offset(k) for k in range(rule.count))
    elif isinstance(rule, EligibleMonthRule):
        # Compute month mask directly instead of constructing a temporary ContractCycle.
        mask = _build_month_mask(rule.months, cyc.exclusion_rules)
        if mask == 0:
            raise InvalidCycleError(
                f"ContractCycle {cyc.cycle_id!r} defines no eligible months."
            )
        items.extend(
            _generate_months_core(
                mask,
                cyc.exclusion_rules,
                anchor_ym,
                rule.count or count_limit or 12,
                None,
                10000,
            )
        )
    elif isinstance(rule, (QuarterlyCycleRule, AnnualCycleRule)):
        months_sub = (
            rule.months & cyc.eligible_months if cyc.eligible_months else rule.months
        )
        end_y = anchor_ym.offset(12 * rule.years) if rule.years is not None else None
        limit = rule.count if rule.count is not None else (
            None if end_y is not None else (count_limit or 12)
        )
        mask = 0
        for m in months_sub:
            mask |= 1 << (m - 1)
        if mask:
            items.extend(
                _generate_months_core(mask, (), anchor_ym, limit, end_y, 10000)
            )
    elif isinstance(rule, DeferredListingRule):
        start_ym = anchor_ym.offset(rule.after_month_offset)
        end_ym = (
            start_ym.offset(12 * rule.horizon_years)
            if rule.horizon_years is not None
            else None
        )
        months_sub = (
            rule.months & cyc.eligible_months if cyc.eligible_months else rule.months
        )
        limit = rule.count if rule.count is not None else (
            None if end_ym is not None else 12
        )
        mask = 0
        for m in months_sub:
            mask |= 1 << (m - 1)
        if mask:
            items.extend(
                _generate_months_core(mask, (), start_ym, limit, end_ym, 10000)
            )
    elif isinstance(rule, HybridListingRule):
        seen: set[Any] = set()
        for sub in rule.rules:
            for item in _eval_rule_tenors(sub, cyc, anchor_date, count_limit):
                if item not in seen:
                    seen.add(item)
                    items.append(item)
    elif isinstance(rule, RollingHorizonRule):
        if rule.horizon_type == ListingHorizonType.ELIGIBLE_CONTRACTS:
            items.extend(
                generate_contract_months(
                    cyc, anchor_ym, count=rule.count or count_limit or 12
                )
            )
        elif rule.horizon_type in _ROLLING_CALENDAR_HORIZONS:
            n_m = rule.months or (12 * rule.years if rule.years else rule.count or 12)
            items.extend(
                generate_contract_months(cyc, anchor_ym, end=anchor_ym.offset(n_m - 1))
            )
        elif rule.horizon_type == ListingHorizonType.ROLLING_ELAPSED:
            days = rule.days or (
                365 * rule.years if rule.years else 30 * (rule.months or 12)
            )
            items.extend(
                generate_contract_months(
                    cyc, anchor_ym, end=anchor_date + timedelta(days=days)
                )
            )
    elif isinstance(rule, FixedHorizonRule):
        if rule.eligible_months:
            mask = _build_month_mask(rule.eligible_months, cyc.exclusion_rules)
            if mask == 0:
                raise InvalidCycleError(
                    f"ContractCycle {cyc.cycle_id!r} defines no eligible months."
                )
            end_ym = (
                YearMonth.from_date(rule.terminal_date)
                if type(rule.terminal_date) is date
                else rule.terminal_date
            )
            items.extend(
                _generate_months_core(
                    mask, cyc.exclusion_rules, anchor_ym, None, end_ym, 10000
                )
            )
        else:
            items.extend(
                generate_contract_months(cyc, anchor_ym, end=rule.terminal_date)
            )
    elif isinstance(rule, SeasonalCycleRule):
        years_n = rule.years or 2
        cnt = 0
        for dy in range(years_n + 1):
            for sname in rule.seasons:
                items.append(Season(anchor_date.year + dy, sname))
                cnt += 1
                if rule.count is not None and cnt >= rule.count:
                    return items
    elif isinstance(rule, ExplicitListingRule):
        items.extend(rule.tenors)
    elif isinstance(rule, ConditionalListingRule):
        chosen = rule.rule if rule.active else rule.otherwise
        if chosen is not None:
            items.extend(_eval_rule_tenors(chosen, cyc, anchor_date, count_limit))
    return items


def generate_contract_tenors(
    cycle: ContractCycle | str,
    start: YearMonth | date | int | None = None,
    count: int | None = None,
    *,
    end: YearMonth | date | None = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[Any, ...]:
    """Generate eligible contract tenors (monthly, quarterly, seasonal, daily, weekly, or irregular)."""
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    if cyc.cycle_type == CycleType.IRREGULAR:
        from .irregular import generate_lme_prompt_curve

        ref = start if type(start) is date else (reference_date or cyc.effective_from)
        curve = generate_lme_prompt_curve(ref, cycle=cyc, as_of=as_of)
        return curve[:count] if count is not None else curve
    if cyc.cycle_type == CycleType.SEASONAL:
        base_y = (
            start.year
            if hasattr(start, "year")
            else (
                start
                if type(start) is int
                else (reference_date or cyc.effective_from).year
            )
        )
        n = count or 4
        return tuple(
            Season(base_y + idx // 2, "SUMMER" if idx % 2 == 0 else "WINTER")
            for idx in range(n)
        )
    if cyc.cycle_type == CycleType.QUARTERLY and cyc.tenor_type.value == "quarterly":
        anchor = _anchor_ym(start, reference_date)
        q = anchor.quarter
        n = count or 8
        return tuple(q.offset(k) for k in range(n))
    if cyc.cycle_type == CycleType.ANNUAL and cyc.tenor_type.value == "annual":
        base_y = (
            start.year
            if hasattr(start, "year")
            else (
                start
                if type(start) is int
                else (reference_date or cyc.effective_from).year
            )
        )
        return tuple(CalendarYear(base_y + k) for k in range(count or 4))
    return generate_contract_months(
        cyc,
        start=start,
        count=count,
        end=end,
        reference_date=reference_date,
        as_of=as_of,
    )


def generate_monthly_cycle(
    cycle: ContractCycle | str, start: Any, count: int = 12, **options
) -> tuple[YearMonth, ...]:
    return generate_contract_months(cycle, start=start, count=count, **options)


def generate_quarterly_cycle(
    start: YearQuarter | date | int, count: int = 8
) -> tuple[YearQuarter, ...]:
    if isinstance(start, YearQuarter):
        base = start
    elif type(start) is date:
        base = YearMonth.from_date(start).quarter
    else:
        base = YearQuarter(start, 1)
    return tuple(base.offset(k) for k in range(count))


def generate_seasonal_cycle(
    start_year: int, count: int = 4, *, seasons: tuple[str, ...] = ("SUMMER", "WINTER")
) -> tuple[Season, ...]:
    n_seasons = len(seasons)
    return tuple(
        Season(start_year + k // n_seasons, seasons[k % n_seasons])
        for k in range(count)
    )


def generate_custom_cycle(
    eligible_months: frozenset[int] | tuple[int, ...],
    start: YearMonth | date,
    count: int = 12,
) -> tuple[YearMonth, ...]:
    """Generate months for an ad-hoc eligible month set without constructing a dummy ContractCycle."""
    months = frozenset(eligible_months)
    if any(type(m) is not int or not 1 <= m <= 12 for m in months):
        raise InvalidCycleError("eligible_months must only contain integers in 1..12.")
    mask = 0
    for m in months:
        mask |= 1 << (m - 1)
    if mask == 0:
        raise InvalidCycleError("ContractCycle 'CUSTOM.ADHOC' defines no eligible months.")
    if type(count) is not int or count < 0 or count > 10000:
        raise InvalidCycleError("count must lie in 0..10000.")
    anchor = _anchor_ym(start, None)
    return _generate_months_core(mask, (), anchor, count, None, 10000)


def generate_serial_contracts(
    reference_date: date, count: int = 12, *, include_current: bool = True
) -> tuple[YearMonth, ...]:
    base = YearMonth.from_date(reference_date)
    offset0 = 0 if include_current else 1
    return tuple(base.offset(offset0 + k) for k in range(count))


def generate_deferred_contracts(
    cycle: ContractCycle,
    reference_date: date,
    *,
    after_months: int = 0,
    years_forward: int = 3,
) -> tuple[YearMonth, ...]:
    start_ym = YearMonth.from_date(reference_date).offset(after_months)
    return generate_contract_months(
        cycle, start=start_ym, end=start_ym.offset(12 * years_forward)
    )


def generate_hybrid_cycle(
    cycle: ContractCycle, reference_date: date
) -> tuple[Any, ...]:
    if not cycle.listing_rules:
        return generate_contract_months(cycle, start=reference_date)
    seen: set[Any] = set()
    items: list[Any] = []
    for rule in cycle.listing_rules:
        for t in _eval_rule_tenors(rule, cycle, reference_date, None):
            if t not in seen:
                seen.add(t)
                items.append(t)
    return sort_contract_chain(items)


def _extract_status_overrides(
    cyc: ContractCycle,
) -> tuple[frozenset[Any], frozenset[Any]]:
    """Pre-aggregate suspended and delisted tenors once per chain build."""
    if not cyc.exclusion_rules:
        return frozenset(), frozenset()
    suspended: set[Any] = set()
    delisted: set[Any] = set()
    for ex in cyc.exclusion_rules:
        if isinstance(ex, SuspensionRule):
            suspended.update(ex.suspended_tenors)
        elif isinstance(ex, DelistingRule):
            delisted.update(ex.delisted_tenors)
    return frozenset(suspended), frozenset(delisted)


def _make_listing(
    cyc: ContractCycle,
    tenor: Any,
    reference_date: date,
    as_of: UTCTimestamp | None,
    *,
    projected: bool = False,
    suspended_tenors: frozenset[Any] | None = None,
    delisted_tenors: frozenset[Any] | None = None,
    cut_d: date | None = None,
    cyc_projected: bool | None = None,
) -> ContractListing:
    if cut_d is None:
        cut_d = as_of.value.date() if as_of is not None else reference_date
    if suspended_tenors is None or delisted_tenors is None:
        suspended_tenors, delisted_tenors = _extract_status_overrides(cyc)
    if cyc_projected is None:
        cyc_projected = cyc.status in _PROJECTED_CAL_STATUSES

    span = tenor_to_date_range(tenor)
    if tenor in delisted_tenors:
        st = ListingStatus.DELISTED
    elif tenor in suspended_tenors:
        st = ListingStatus.SUSPENDED
    elif span.end <= cut_d:
        st = ListingStatus.EXPIRED
    elif projected or cyc_projected:
        st = ListingStatus.PROJECTED
    else:
        st = ListingStatus.ACTIVE

    return ContractListing(
        listing_id=f"{cyc.product_id}:{tenor}",
        product_id=cyc.product_id,
        exchange_id=cyc.exchange_id,
        tenor=tenor,
        first_listing_at=cyc.provenance.published_at,
        first_trade_at=None,
        last_trade_at=None,
        status=st,
        listing_rule_id=cyc.cycle_id,
        cycle_version=cyc.version,
        as_of=as_of,
        is_projected=(st == ListingStatus.PROJECTED),
        provenance=(cyc.provenance,),
    )


def get_eligible_contracts(
    cycle: ContractCycle | str,
    *,
    reference_date: date,
    count: int = 12,
    as_of: Any = None,
) -> tuple[Any, ...]:
    return generate_contract_tenors(
        cycle,
        start=reference_date,
        count=count,
        reference_date=reference_date,
        as_of=as_of,
    )


def get_listed_contracts(
    cycle: ContractCycle | str,
    *,
    reference_date: date,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[ContractListing, ...]:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    cutoff = (
        None
        if as_of is None
        else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
    )
    tenors = (
        generate_hybrid_cycle(cyc, reference_date)
        if cyc.listing_rules
        else generate_contract_tenors(
            cyc, start=reference_date, reference_date=reference_date, as_of=cutoff
        )
    )
    # Precompute invariant lookup sets and flags once outside the listing comprehension.
    suspended, delisted = _extract_status_overrides(cyc)
    cut_d = cutoff.value.date() if cutoff is not None else reference_date
    cyc_projected = cyc.status in _PROJECTED_CAL_STATUSES
    return tuple(
        _make_listing(
            cyc,
            t,
            reference_date,
            cutoff,
            suspended_tenors=suspended,
            delisted_tenors=delisted,
            cut_d=cut_d,
            cyc_projected=cyc_projected,
        )
        for t in tenors
    )


def get_active_contracts(
    cycle: ContractCycle | str, *, reference_date: date, as_of: Any = None
) -> tuple[ContractListing, ...]:
    return tuple(
        c
        for c in get_listed_contracts(cycle, reference_date=reference_date, as_of=as_of)
        if c.status in _TRADABLE_STATUSES
    )


def get_projected_contracts(
    cycle: ContractCycle | str,
    *,
    reference_date: date,
    count: int = 12,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[ContractListing, ...]:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    cutoff = (
        None
        if as_of is None
        else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
    )
    listed_set = {
        c.tenor
        for c in get_listed_contracts(cyc, reference_date=reference_date, as_of=cutoff)
    }
    eligible = generate_contract_tenors(
        cyc,
        start=reference_date,
        count=count,
        reference_date=reference_date,
        as_of=cutoff,
    )
    suspended, delisted = _extract_status_overrides(cyc)
    cut_d = cutoff.value.date() if cutoff is not None else reference_date
    cyc_projected = cyc.status in _PROJECTED_CAL_STATUSES
    return tuple(
        _make_listing(
            cyc,
            t,
            reference_date,
            cutoff,
            projected=(t not in listed_set),
            suspended_tenors=suspended,
            delisted_tenors=delisted,
            cut_d=cut_d,
            cyc_projected=cyc_projected,
        )
        for t in eligible
        if t not in listed_set or cyc_projected
    )


def get_expired_contracts(
    listings: tuple[ContractListing, ...] | list[ContractListing],
) -> tuple[ContractListing, ...]:
    return tuple(c for c in listings if c.status == ListingStatus.EXPIRED)


def get_next_eligible_contract(
    cycle: ContractCycle | str,
    current: YearMonth | date,
    *,
    inclusive: bool = False,
    as_of: Any = None,
) -> Any:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    start_ym = YearMonth.from_date(current) if type(current) is date else current
    probe = start_ym if inclusive else start_ym.offset(1)
    return generate_contract_months(cyc, start=probe, count=1)[0]


def get_previous_eligible_contract(
    cycle: ContractCycle | str,
    current: YearMonth | date,
    *,
    inclusive: bool = False,
    as_of: Any = None,
) -> Any:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    cur_ym = YearMonth.from_date(current) if type(current) is date else current
    probe = cur_ym if inclusive else cur_ym.offset(-1)
    y, m = probe.year, probe.month
    mask = cyc._month_mask
    # Step (year, month) integers directly without allocating YearMonth on non-eligible months.
    for _ in range(120):
        if mask & (1 << (m - 1)):
            return YearMonth(y, m)
        if m == 1:
            y -= 1
            m = 12
        else:
            m -= 1
    raise UnsupportedContractMonthError(f"No eligible month found before {current}.")


def get_next_listed_contract(chain: tuple[Any, ...], current: Any) -> Any:
    """O(N) single-pass lookup for the earliest listed contract strictly after *current*."""
    best: Any = None
    best_tenor: Any = None
    _cmp = compare_tenors
    for item in chain:
        t = item.tenor if isinstance(item, ContractListing) else item
        if _cmp(t, current) > 0 and (best is None or _cmp(t, best_tenor) < 0):
            best = item
            best_tenor = t
    if best is None:
        raise ListingHorizonExceededError(f"No listed contract follows {current}.")
    return best


def get_previous_listed_contract(chain: tuple[Any, ...], current: Any) -> Any:
    """O(N) single-pass lookup for the latest listed contract strictly before *current*."""
    best: Any = None
    best_tenor: Any = None
    _cmp = compare_tenors
    for item in chain:
        t = item.tenor if isinstance(item, ContractListing) else item
        if _cmp(t, current) < 0 and (best is None or _cmp(t, best_tenor) > 0):
            best = item
            best_tenor = t
    if best is None:
        raise ListingHorizonExceededError(f"No listed contract precedes {current}.")
    return best


def build_contract_chain(contracts: tuple[Any, ...] | list[Any]) -> tuple[Any, ...]:
    seen = set()
    unique = []
    for c in contracts:
        key = c.tenor if isinstance(c, ContractListing) else c
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return sort_contract_chain(unique)


def sort_contract_chain(contracts: tuple[Any, ...] | list[Any]) -> tuple[Any, ...]:
    return tuple(sorted(contracts, key=_CHAIN_SORT_KEY))


def get_contract_chain(
    cycle: ContractCycle | str,
    *,
    reference_date: date,
    as_of: datetime | UTCTimestamp | None = None,
    policy: ContractSelectionPolicy | str = ContractSelectionPolicy.EARLIEST_ELIGIBLE,
    as_listings: bool = False,
) -> tuple[Any, ...]:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    pol = ContractSelectionPolicy.from_wire(policy)
    listings = get_listed_contracts(cyc, reference_date=reference_date, as_of=as_of)
    filtered = filter_contract_chain(
        listings, reference_date=reference_date, policy=pol
    )
    return filtered if as_listings else tuple(item.tenor for item in filtered)


def get_chain_as_of(
    cycle_or_ledger: Any,
    *,
    reference_date: date,
    as_of: datetime | UTCTimestamp,
    **options,
) -> tuple[Any, ...]:
    from .historical import ListingLedger, reconstruct_contract_chain

    if isinstance(cycle_or_ledger, ListingLedger):
        return reconstruct_contract_chain(
            cycle_or_ledger, as_of=as_of, reference_date=reference_date, **options
        )
    return get_contract_chain(
        cycle_or_ledger, reference_date=reference_date, as_of=as_of, **options
    )


def get_contract_chain_as_of(
    cycle_or_ledger: Any,
    *,
    reference_date: date,
    as_of: datetime | UTCTimestamp,
    **options,
) -> tuple[Any, ...]:
    return get_chain_as_of(
        cycle_or_ledger, reference_date=reference_date, as_of=as_of, **options
    )


def filter_contract_chain(
    chain: tuple[Any, ...] | list[Any],
    *,
    reference_date: date | None = None,
    policy: ContractSelectionPolicy | str = ContractSelectionPolicy.EARLIEST_ACTIVE,
    minimum_remaining_days: int | None = None,
    allowed_tenors: frozenset[Any] | None = None,
) -> tuple[Any, ...]:
    pol = ContractSelectionPolicy.from_wire(policy)

    # Hoist policy flags outside the loop.
    exclude_inactive = pol in _ACTIVE_POLICIES
    require_tradable = pol == ContractSelectionPolicy.EARLIEST_TRADABLE
    exclude_delivery = (
        pol == ContractSelectionPolicy.EXCLUDE_DELIVERY_PERIOD
        and reference_date is not None
    )
    check_min_days = (
        pol == ContractSelectionPolicy.MINIMUM_TIME_REMAINING
        and reference_date is not None
        and minimum_remaining_days is not None
    )
    check_allowed = (
        pol == ContractSelectionPolicy.EXPLICIT_CONTRACT_SET
        and allowed_tenors is not None
    )

    out = []
    append = out.append
    for item in chain:
        is_listing = isinstance(item, ContractListing)
        t = item.tenor if is_listing else item
        st = item.status if is_listing else None
        if exclude_inactive and st in _INACTIVE_STATUSES:
            continue
        if require_tradable and st is not None and st not in _TRADABLE_STATUSES:
            continue
        if exclude_delivery and tenor_to_date_range(t).contains(reference_date):
            continue
        if check_min_days:
            if (tenor_to_date_range(t).start - reference_date).days < minimum_remaining_days:  # type: ignore[operator]
                continue
        if check_allowed and t not in allowed_tenors:  # type: ignore[operator]
            continue
        append(item)
    return tuple(out)


def slice_contract_chain(
    chain: tuple[Any, ...], start: int = 0, stop: int | None = None
) -> tuple[Any, ...]:
    return sort_contract_chain(chain)[start:stop]


def get_front_contract(
    chain_or_cycle: Any,
    *,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    policy: ContractSelectionPolicy | str = ContractSelectionPolicy.EARLIEST_ACTIVE,
) -> Any:
    return get_nth_contract(
        chain_or_cycle,
        ordinal=1,
        reference_date=reference_date,
        as_of=as_of,
        policy=policy,
    )


def get_nth_contract(
    chain_or_cycle: Any,
    ordinal: int = 1,
    *,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    policy: ContractSelectionPolicy | str = ContractSelectionPolicy.EARLIEST_ACTIVE,
) -> Any:
    if type(ordinal) is not int or ordinal <= 0:
        raise InvalidCycleError("Contract ordinal must be a 1-based positive integer.")
    if isinstance(chain_or_cycle, ContractCycle) or type(chain_or_cycle) is str:
        if reference_date is None:
            raise InvalidCycleError(
                "reference_date is required when selecting nth contract from a cycle."
            )
        chain = get_contract_chain(
            chain_or_cycle, reference_date=reference_date, as_of=as_of, policy=policy
        )
    else:
        chain = filter_contract_chain(
            sort_contract_chain(chain_or_cycle),
            reference_date=reference_date,
            policy=policy,
        )
    if ordinal > len(chain):
        raise ListingHorizonExceededError(
            f"Requested contract #{ordinal} exceeds chain length {len(chain)}."
        )
    return chain[ordinal - 1]


def get_nearest_contract(chain: tuple[Any, ...], reference_date: date) -> Any:
    """O(N) nearest-contract selection using tenor order as the tie-breaker."""
    if not chain:
        raise ListingHorizonExceededError(
            "Cannot pick nearest contract from empty chain."
        )
    return min(
        chain,
        key=lambda item: (
            abs(
                (
                    tenor_to_date_range(
                        item.tenor if isinstance(item, ContractListing) else item
                    ).start
                    - reference_date
                ).days
            ),
            _CHAIN_SORT_KEY(item),
        ),
    )


def get_deferred_contract(chain_or_cycle: Any, offset: int = 2, **options) -> Any:
    return get_nth_contract(chain_or_cycle, ordinal=offset, **options)


def get_contract_before(chain: tuple[Any, ...], target: Any) -> Any:
    return get_previous_listed_contract(chain, target)


def get_contract_after(chain: tuple[Any, ...], target: Any) -> Any:
    return get_next_listed_contract(chain, target)


def get_contract_position(chain: tuple[Any, ...], target: Any) -> int:
    ordered = sort_contract_chain(chain)
    for idx, item in enumerate(ordered, start=1):
        t = item.tenor if isinstance(item, ContractListing) else item
        if t == target:
            return idx
    raise ContractNotListedError(f"Tenor {target!r} is not present in contract chain.")


def get_contract_distance(chain: tuple[Any, ...], start: Any, end: Any) -> int:
    """Compute signed contract distance with a single sort instead of two."""
    ordered = sort_contract_chain(chain)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, item in enumerate(ordered, start=1):
        t = item.tenor if isinstance(item, ContractListing) else item
        if start_idx is None and t == start:
            start_idx = idx
        if end_idx is None and t == end:
            end_idx = idx
        if start_idx is not None and end_idx is not None:
            return end_idx - start_idx
    if end_idx is None:
        raise ContractNotListedError(f"Tenor {end!r} is not present in contract chain.")
    raise ContractNotListedError(f"Tenor {start!r} is not present in contract chain.")


def compare_contract_chains(
    before: tuple[Any, ...], after: tuple[Any, ...]
) -> dict[str, tuple[Any, ...]]:
    tb = {item.tenor if isinstance(item, ContractListing) else item for item in before}
    ta = {item.tenor if isinstance(item, ContractListing) else item for item in after}
    return {
        "added": sort_contract_chain(tuple(ta - tb)),
        "removed": sort_contract_chain(tuple(tb - ta)),
        "retained": sort_contract_chain(tuple(ta & tb)),
    }


def validate_contract_listing(
    cycle: ContractCycle | str,
    tenor: Any,
    *,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    require_listed: bool = False,
) -> ListingStatus:
    """Distinguish valid/eligible/listed status cleanly for a candidate tenor."""
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    if isinstance(tenor, YearMonth):
        if not cyc.is_month_eligible(tenor.month):
            raise UnsupportedContractMonthError(
                f"Month {tenor} ({tenor.month_code.value}) is not eligible under {cyc.cycle_id} "
                f"(eligible_months={sorted(cyc.eligible_months)})."
            )
    elif hasattr(tenor, "month") and not cyc.is_month_eligible(tenor.month):
        raise UnsupportedContractMonthError(
            f"Month {tenor} is not eligible under {cyc.cycle_id}."
        )

    if reference_date is not None:
        # Linear scan avoids allocating a full {tenor: listing} dict for a single lookup.
        for c in get_listed_contracts(cyc, reference_date=reference_date, as_of=as_of):
            if c.tenor == tenor:
                return c.status
        if require_listed:
            raise ContractNotListedError(
                f"Eligible tenor {tenor} is not listed as of {reference_date} under {cyc.cycle_id}."
            )
    return ListingStatus.ELIGIBLE


def explain_contract_listing(
    cycle: ContractCycle | str,
    tenor: Any,
    *,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
) -> dict[str, Any]:
    cyc = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, as_of=as_of)
    )
    eligible = cyc.is_month_eligible(tenor.month) if hasattr(tenor, "month") else True
    listing = None
    status = ListingStatus.ELIGIBLE if eligible else ListingStatus.VALID
    if eligible and reference_date is not None:
        for c in get_listed_contracts(cyc, reference_date=reference_date, as_of=as_of):
            if c.tenor == tenor:
                listing = c
                status = c.status
                break
    return {
        "cycle_id": cyc.cycle_id,
        "product_id": cyc.product_id,
        "exchange_id": cyc.exchange_id,
        "tenor": tenor,
        "eligible": eligible,
        "listed": listing is not None,
        "status": status,
        "cycle_version": cyc.version,
        "verification_status": cyc.provenance.verification_status.value,
    }


__all__ = (
    "build_contract_chain",
    "compare_contract_chains",
    "explain_contract_listing",
    "filter_contract_chain",
    "generate_contract_months",
    "generate_contract_tenors",
    "generate_custom_cycle",
    "generate_deferred_contracts",
    "generate_hybrid_cycle",
    "generate_monthly_cycle",
    "generate_quarterly_cycle",
    "generate_seasonal_cycle",
    "generate_serial_contracts",
    "get_active_contracts",
    "get_chain_as_of",
    "get_contract_after",
    "get_contract_before",
    "get_contract_chain",
    "get_contract_chain_as_of",
    "get_contract_distance",
    "get_contract_position",
    "get_deferred_contract",
    "get_eligible_contracts",
    "get_expired_contracts",
    "get_front_contract",
    "get_listed_contracts",
    "get_nearest_contract",
    "get_next_eligible_contract",
    "get_next_listed_contract",
    "get_nth_contract",
    "get_previous_eligible_contract",
    "get_previous_listed_contract",
    "get_projected_contracts",
    "slice_contract_chain",
    "sort_contract_chain",
    "validate_contract_listing",
)
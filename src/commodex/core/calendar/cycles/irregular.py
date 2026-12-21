"""LME-style irregular, daily, weekly Wednesday, and third-Wednesday monthly prompt engine."""

from __future__ import annotations

from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from threading import RLock
from typing import Any

from .. import adjustments as adj
from .. import business_days as bd
from .. import calendar_days as cd
from .. import ordinals as ord_mod
from ..enums import CalendarStatus
from ..exceptions import (
    ConflictingPromptOverrideError,
    InvalidPromptDateError,
    InvalidPromptHorizonError,
    PromptDateUnavailableError,
    UnknownCycleError,
)
from ..prompts.enums import LMEPromptType
from ..tenors import PromptDateTenor
from ..types import CalendarProvenance, UTCTimestamp, YearMonth

_VALID_ACTIONS = frozenset({"exclude", "retain", "move"})
_FORWARD_CONVENTIONS = frozenset({"following", "modified_following"})
_ONE_DAY = timedelta(days=1)
_SEVEN_DAYS = timedelta(days=7)
_DATE_FROMORDINAL = date.fromordinal


@dataclass(frozen=True, slots=True)
class PromptOverrideNotice:
    """Published prompt-date addition, holiday retention, exclusion, or movement notice."""

    prompt_date: date
    action: str  # "exclude" | "retain" | "move"
    replacement_date: date | None = None
    published_at: UTCTimestamp | None = None
    effective_from: date = date(1900, 1, 1)
    reason: str = "prompt_override"
    status: CalendarStatus = CalendarStatus.CONFIRMED

    def __post_init__(self) -> None:
        if type(self.prompt_date) is not date:
            raise InvalidPromptDateError(
                "PromptOverrideNotice.prompt_date must be exact date."
            )
        act = str(self.action).strip().lower()
        if act not in _VALID_ACTIONS:
            raise InvalidPromptDateError(
                f"PromptOverrideNotice action must be exclude/retain/move, got {self.action!r}."
            )
        object.__setattr__(self, "action", act)
        if act == "move":
            if type(self.replacement_date) is not date:
                raise InvalidPromptDateError("action='move' requires replacement_date.")
        elif self.replacement_date is not None:
            raise InvalidPromptDateError(
                "replacement_date only applies to action='move'."
            )
        if self.published_at is not None and not isinstance(
            self.published_at, UTCTimestamp
        ):
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at))
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))


@dataclass(frozen=True, slots=True)
class LMEPromptConfig:
    """Product-specific LME prompt rule configuration (no hardcoded 123-month assumption)."""

    product_id: str
    cash_lag_days: int = 2
    tom_lag_days: int = 1
    rolling_3m_months: int = 3
    daily_horizon_months: int = 3
    weekly_horizon_months: int = 6
    max_horizon_months: int = 27
    third_wednesday_monthly: bool = True
    weekly_weekday: int = 2  # Wednesday
    three_month_convention: str = "modified_following"
    prompt_convention: str = "preceding"
    calendar_id: str | None = None
    overrides: tuple[PromptOverrideNotice, ...] = ()
    effective_from: date = date(1900, 1, 1)
    effective_to: date | None = None
    version: str = "1.0"
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        if type(self.product_id) is not str or not self.product_id.strip():
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.product_id must be non-empty."
            )
        # Direct integer checks avoid dynamic getattr() loop overhead.
        if type(self.cash_lag_days) is not int or self.cash_lag_days < 0:
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.cash_lag_days must be non-negative int."
            )
        if type(self.tom_lag_days) is not int or self.tom_lag_days < 0:
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.tom_lag_days must be non-negative int."
            )
        if type(self.rolling_3m_months) is not int or self.rolling_3m_months < 0:
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.rolling_3m_months must be non-negative int."
            )
        if type(self.daily_horizon_months) is not int or self.daily_horizon_months < 0:
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.daily_horizon_months must be non-negative int."
            )
        if (
            type(self.weekly_horizon_months) is not int
            or self.weekly_horizon_months < 0
        ):
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.weekly_horizon_months must be non-negative int."
            )
        if type(self.max_horizon_months) is not int or self.max_horizon_months < 0:
            raise InvalidPromptHorizonError(
                "LMEPromptConfig.max_horizon_months must be non-negative int."
            )
        if self.max_horizon_months == 0:
            raise InvalidPromptHorizonError("max_horizon_months must be positive.")
        if self.daily_horizon_months > self.max_horizon_months:
            raise InvalidPromptHorizonError(
                "daily_horizon_months cannot exceed max_horizon_months."
            )

        ovs = (
            self.overrides
            if type(self.overrides) is tuple
            else tuple(self.overrides)
        )
        if ovs:
            # Validate same-date exclusion vs retention conflict only when overrides exist.
            by_date: dict[date, set[str]] = {}
            for ov in ovs:
                by_date.setdefault(ov.prompt_date, set()).add(ov.action)
            for day, actions in by_date.items():
                if "exclude" in actions and "retain" in actions:
                    raise ConflictingPromptOverrideError(
                        f"Prompt overrides both exclude and retain {day.isoformat()}.",
                        requested_date=day,
                    )
        object.__setattr__(self, "overrides", ovs)


# Known product-specific max horizons from exchange prompt structure conventions.
DEFAULT_LME_CONFIGS: dict[str, LMEPromptConfig] = {
    "LME.COPPER": LMEPromptConfig("LME.COPPER", max_horizon_months=123),
    "LME.CA": LMEPromptConfig("LME.CA", max_horizon_months=123),
    "LME.ALUMINIUM": LMEPromptConfig("LME.ALUMINIUM", max_horizon_months=123),
    "LME.AH": LMEPromptConfig("LME.AH", max_horizon_months=123),
    "LME.ZINC": LMEPromptConfig("LME.ZINC", max_horizon_months=63),
    "LME.ZS": LMEPromptConfig("LME.ZS", max_horizon_months=63),
    "LME.NICKEL": LMEPromptConfig("LME.NICKEL", max_horizon_months=63),
    "LME.NI": LMEPromptConfig("LME.NI", max_horizon_months=63),
    "LME.LEAD": LMEPromptConfig("LME.LEAD", max_horizon_months=63),
    "LME.PB": LMEPromptConfig("LME.PB", max_horizon_months=63),
    "LME.TIN": LMEPromptConfig("LME.TIN", max_horizon_months=15),
    "LME.SN": LMEPromptConfig("LME.SN", max_horizon_months=15),
    "LME.ALUMINIUM_ALLOY": LMEPromptConfig(
        "LME.ALUMINIUM_ALLOY", max_horizon_months=27
    ),
    "LME.NASAAC": LMEPromptConfig("LME.NASAAC", max_horizon_months=27),
    "LME.COBALT": LMEPromptConfig("LME.COBALT", max_horizon_months=15),
}

# Reusable fallback config to avoid per-call allocations in adjust_lme_prompt_date().
_GENERIC_LME_CONFIG = LMEPromptConfig("LME.GENERIC", max_horizon_months=27)

_LME_BD_INDEX_CACHE: OrderedDict[tuple[Any, ...], tuple[date, ...]] = OrderedDict()
_LME_BD_INDEX_LOCK = RLock()


@dataclass(frozen=True, slots=True)
class _IndexedOverrides:
    """Pre-indexed O(1) lookup structures for visible prompt overrides."""

    moves: dict[date, date]
    retained: frozenset[date]
    excluded: frozenset[date]
    has_special: bool  # True if any retain or exclude override exists


_EMPTY_INDEXED_OVERRIDES = _IndexedOverrides(
    moves={}, retained=frozenset(), excluded=frozenset(), has_special=False
)


def _resolve_config(
    product_id: str | None, config: LMEPromptConfig | None, cycle: Any = None
) -> LMEPromptConfig:
    if config is not None:
        if not isinstance(config, LMEPromptConfig):
            raise InvalidPromptDateError("Expected LMEPromptConfig.")
        return config
    if cycle is not None:
        return LMEPromptConfig(
            product_id=cycle.product_id,
            daily_horizon_months=getattr(cycle, "lme_daily_months", 3),
            weekly_horizon_months=getattr(cycle, "lme_weekly_months", 6),
            max_horizon_months=cycle.maximum_prompt_months or 27,
            calendar_id=cycle.calendar_id,
            version=cycle.version,
            provenance=cycle.provenance,
        )
    if product_id is not None:
        key = product_id.strip().upper()
        hit = DEFAULT_LME_CONFIGS.get(key) or DEFAULT_LME_CONFIGS.get(f"LME.{key}")
        if hit is not None:
            return hit
        # Try registry cycle if defined.
        try:
            from .base import get_contract_cycle

            cyc = get_contract_cycle(product=product_id)
            if cyc.maximum_prompt_months is not None:
                return LMEPromptConfig(
                    product_id=cyc.product_id,
                    daily_horizon_months=cyc.lme_daily_months,
                    weekly_horizon_months=cyc.lme_weekly_months,
                    max_horizon_months=cyc.maximum_prompt_months,
                    calendar_id=cyc.calendar_id,
                    version=cyc.version,
                    provenance=cyc.provenance,
                )
        except UnknownCycleError:
            return LMEPromptConfig(product_id=key, max_horizon_months=27)
        return LMEPromptConfig(product_id=key, max_horizon_months=27)
    raise InvalidPromptHorizonError(
        "Supply an explicit LMEPromptConfig or product_id; do not hardcode a universal horizon."
    )


def _check_date(value: Any, label: str = "reference_date") -> date:
    if type(value) is not date:
        raise InvalidPromptDateError(f"{label} must be an exact datetime.date.")
    return value


def _visible_overrides(
    config: LMEPromptConfig, as_of: datetime | UTCTimestamp | None
) -> tuple[PromptOverrideNotice, ...]:
    # Fast path: most configs carry no overrides.
    if not config.overrides:
        return ()
    cutoff = (
        None
        if as_of is None
        else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
    )
    visible = tuple(
        ov
        for ov in config.overrides
        if (cutoff is None or ov.published_at is None or ov.published_at <= cutoff)
        and ov.status != CalendarStatus.WITHDRAWN
    )
    if not visible:
        return ()
    by_date: dict[date, set[str]] = {}
    for ov in visible:
        by_date.setdefault(ov.prompt_date, set()).add(ov.action)
    for d, acts in by_date.items():
        if "exclude" in acts and "retain" in acts:
            raise ConflictingPromptOverrideError(
                f"Conflicting prompt overrides at {d.isoformat()}.", requested_date=d
            )
    return visible


def _index_overrides(
    config: LMEPromptConfig, as_of: datetime | UTCTimestamp | None
) -> _IndexedOverrides:
    """Build O(1) lookup structures for visible overrides once per batch."""
    visible = _visible_overrides(config, as_of)
    if not visible:
        return _EMPTY_INDEXED_OVERRIDES
    moves: dict[date, date] = {}
    retained: set[date] = set()
    excluded: set[date] = set()
    for ov in visible:
        if ov.action == "move" and ov.replacement_date is not None:
            # First matching move wins, matching original linear scan semantics.
            moves.setdefault(ov.prompt_date, ov.replacement_date)
        elif ov.action == "retain":
            retained.add(ov.prompt_date)
        elif ov.action == "exclude":
            excluded.add(ov.prompt_date)
    return _IndexedOverrides(
        moves=moves,
        retained=frozenset(retained),
        excluded=frozenset(excluded),
        has_special=bool(retained or excluded),
    )


def _adj_options(
    calendar: Any, registry: Any, as_of: datetime | UTCTimestamp | None
) -> dict[str, Any]:
    opts: dict[str, Any] = {}
    if registry is not None:
        opts["registry"] = registry
        if isinstance(calendar, str):
            opts["calendar_id"] = calendar
        elif calendar is not None:
            opts["calendar"] = calendar
    elif calendar is not None:
        opts["calendar"] = calendar
    if as_of is not None:
        opts["as_of"] = as_of
    return opts


def _is_good_business_day_opts(day: date, opts: dict[str, Any]) -> bool:
    """Check business-day eligibility using a prebuilt options dict."""
    if opts:
        res = bd.is_business_day(day, **opts)
        return getattr(res, "value", res)
    return bd.is_business_day(day)


def _is_good_business_day(
    day: date, calendar: Any, registry: Any, as_of: datetime | UTCTimestamp | None
) -> bool:
    return _is_good_business_day_opts(day, _adj_options(calendar, registry, as_of))


def _adjust_prompt_date_fast(
    d: date,
    convention: str,
    opts: dict[str, Any],
    indexed: _IndexedOverrides,
) -> date:
    """Adjust a single prompt date using prebuilt options and O(1) override indices."""
    moved = indexed.moves.get(d)
    if moved is not None:
        return moved
    if d in indexed.retained:
        return d

    # Fast path: no retain/exclude overrides -> delegate directly to adjust_business_date().
    if not indexed.has_special:
        if _is_good_business_day_opts(d, opts):
            return d
        res = adj.adjust_business_date(d, convention, **opts)
        return getattr(res, "value", res)

    excluded = indexed.excluded
    retained = indexed.retained
    if d not in excluded and _is_good_business_day_opts(d, opts):
        return d

    # Bounded manual search honouring special prompt exclusions & retentions.
    d_ord = d.toordinal()
    d_month = d.month
    direction = 1 if convention in _FORWARD_CONVENTIONS else -1
    mod_following = convention == "modified_following"

    for offset in range(1, 32):
        cand = _DATE_FROMORDINAL(d_ord + direction * offset)
        if mod_following and cand.month != d_month:
            break
        if cand not in excluded and (
            cand in retained or _is_good_business_day_opts(cand, opts)
        ):
            return cand
    if mod_following:
        for offset in range(1, 32):
            cand = _DATE_FROMORDINAL(d_ord - offset)
            if cand.month == d_month and cand not in excluded and (
                cand in retained or _is_good_business_day_opts(cand, opts)
            ):
                return cand
    raise PromptDateUnavailableError(
        f"Cannot find valid LME prompt date near {d.isoformat()}."
    )


def adjust_lme_prompt_date(
    nominal_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    convention: str = "modified_following",
    config: LMEPromptConfig | None = None,
    product_id: str | None = None,
    cycle: Any = None,
) -> date:
    """Adjust a nominal LME prompt date respecting business days and special prompt notices."""
    d = _check_date(nominal_date, "nominal_date")
    cfg = (
        _resolve_config(product_id, config, cycle)
        if (config or product_id or cycle)
        else _GENERIC_LME_CONFIG
    )
    indexed = _index_overrides(cfg, as_of)
    opts = _adj_options(calendar, registry, as_of)
    return _adjust_prompt_date_fast(d, convention, opts, indexed)


def resolve_cash_prompt(
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> PromptDateTenor:
    """Resolve rolling spot/Cash prompt (standard T+2 business days forward)."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    opts = _adj_options(calendar, registry, as_of)
    shifted = bd.add_business_days(ref, cfg.cash_lag_days, **opts)
    target = getattr(shifted, "value", shifted)
    final_d = _adjust_prompt_date_fast(
        target, "following", opts, _index_overrides(cfg, as_of)
    )
    return PromptDateTenor(
        prompt_date=final_d,
        prompt_type=LMEPromptType.CASH,
        product_id=cfg.product_id,
        is_rolling=True,
        rolling_code="CASH",
        reference_date=ref,
        calendar_id=cfg.calendar_id,
        as_of=as_of,
    )


def resolve_tom_prompt(
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> PromptDateTenor:
    """Resolve rolling Tom (Tomorrow, T+1 business day) prompt."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    opts = _adj_options(calendar, registry, as_of)
    shifted = bd.add_business_days(ref, cfg.tom_lag_days, **opts)
    target = getattr(shifted, "value", shifted)
    final_d = _adjust_prompt_date_fast(
        target, "following", opts, _index_overrides(cfg, as_of)
    )
    return PromptDateTenor(
        prompt_date=final_d,
        prompt_type=LMEPromptType.TOM,
        product_id=cfg.product_id,
        is_rolling=True,
        rolling_code="TOM",
        reference_date=ref,
        calendar_id=cfg.calendar_id,
        as_of=as_of,
    )


def resolve_rolling_prompt(
    reference_date: date,
    months: int = 3,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
    target_date: date | None = None,
    rolling_code: str | None = None,
) -> PromptDateTenor:
    """Resolve a rolling N-month (e.g. 3M, 15M) or explicit horizon prompt respecting product max horizon."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    if type(months) is not int or months < 0:
        raise InvalidPromptHorizonError(
            "Rolling prompt months must be a non-negative integer."
        )
    if months > cfg.max_horizon_months:
        raise InvalidPromptHorizonError(
            f"Rolling prompt {months}M exceeds maximum horizon {cfg.max_horizon_months}M for {cfg.product_id}."
        )
    nominal = (
        _check_date(target_date, "target_date")
        if target_date is not None
        else cd.add_months(ref, months, end_of_month="clamp")
    )
    opts = _adj_options(calendar, registry, as_of)
    final_d = _adjust_prompt_date_fast(
        nominal, cfg.three_month_convention, opts, _index_overrides(cfg, as_of)
    )
    ptype = (
        LMEPromptType.ROLLING_3M
        if months == 3 and target_date is None
        else LMEPromptType.ROLLING_MONTHS
    )
    code = rolling_code or f"{months}M"
    return PromptDateTenor(
        prompt_date=final_d,
        prompt_type=ptype,
        product_id=cfg.product_id,
        is_rolling=True,
        rolling_code=code,
        reference_date=ref,
        calendar_id=cfg.calendar_id,
        as_of=as_of,
    )


def resolve_three_month_prompt(
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> PromptDateTenor:
    """Resolve LME rolling benchmark 3-month (3M) prompt date from ``reference_date``."""
    return resolve_rolling_prompt(
        reference_date,
        months=3,
        calendar=calendar,
        registry=registry,
        as_of=as_of,
        product_id=product_id,
        config=config,
        cycle=cycle,
        rolling_code="3M",
    )


def _cached_business_range(
    start: date, end: date, calendar: Any, registry: Any, as_of: Any
) -> tuple[date, ...]:
    cal_id = (
        calendar
        if isinstance(calendar, str)
        else getattr(calendar, "calendar_id", id(calendar))
    )
    as_of_key = (
        None
        if as_of is None
        else (
            as_of.isoformat()
            if isinstance(as_of, UTCTimestamp)
            else UTCTimestamp(as_of).isoformat()
        )
    )
    key = (
        start,
        end,
        cal_id,
        id(registry) if registry is not None else None,
        as_of_key,
    )
    with _LME_BD_INDEX_LOCK:
        hit = _LME_BD_INDEX_CACHE.get(key)
        if hit is not None:
            _LME_BD_INDEX_CACHE.move_to_end(key)
            return hit
    opts = _adj_options(calendar, registry, as_of)
    dates = bd.business_date_range(start, end, **opts)
    with _LME_BD_INDEX_LOCK:
        _LME_BD_INDEX_CACHE[key] = dates
        if len(_LME_BD_INDEX_CACHE) > 512:
            _LME_BD_INDEX_CACHE.popitem(last=False)
    return dates


def generate_daily_prompts(
    reference_date: date,
    *,
    end_date: date | None = None,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> tuple[PromptDateTenor, ...]:
    """Generate consecutive daily business prompts from Cash through ``daily_horizon_months`` (~3M)."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    start_p = resolve_cash_prompt(
        ref, calendar=calendar, registry=registry, as_of=as_of, config=cfg
    ).prompt_date
    limit_d = (
        end_date
        if end_date is not None
        else resolve_rolling_prompt(
            ref,
            months=cfg.daily_horizon_months,
            calendar=calendar,
            registry=registry,
            as_of=as_of,
            config=cfg,
        ).prompt_date
    )
    base_days = _cached_business_range(
        start_p, limit_d + _ONE_DAY, calendar, registry, as_of
    )
    indexed = _index_overrides(cfg, as_of)
    if indexed.has_special:
        retained_in_range = {
            d for d in indexed.retained if start_p <= d <= limit_d
        }
        valid_days: Any = sorted((set(base_days) - indexed.excluded) | retained_in_range)
    else:
        # Fast path: business_date_range() is already sorted and unique.
        valid_days = base_days

    prod_id = cfg.product_id
    cal_id = cfg.calendar_id
    return tuple(
        PromptDateTenor(
            prompt_date=d,
            prompt_type=LMEPromptType.DAILY,
            product_id=prod_id,
            is_rolling=False,
            calendar_id=cal_id,
            as_of=as_of,
        )
        for d in valid_days
    )


def generate_weekly_prompts(
    reference_date: date,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> tuple[PromptDateTenor, ...]:
    """Generate weekly Wednesday prompts between 3M and 6M."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    s_d = (
        start_date
        if start_date is not None
        else resolve_rolling_prompt(
            ref,
            months=cfg.daily_horizon_months,
            calendar=calendar,
            registry=registry,
            as_of=as_of,
            config=cfg,
        ).prompt_date
        + _ONE_DAY
    )
    e_d = (
        end_date
        if end_date is not None
        else resolve_rolling_prompt(
            ref,
            months=cfg.weekly_horizon_months,
            calendar=calendar,
            registry=registry,
            as_of=as_of,
            config=cfg,
        ).prompt_date
    )

    # Hoist options and override index once before stepping through weeks.
    opts = _adj_options(calendar, registry, as_of)
    indexed = _index_overrides(cfg, as_of)
    conv = cfg.prompt_convention
    prod_id = cfg.product_id
    cal_id = cfg.calendar_id

    offset = (cfg.weekly_weekday - s_d.weekday()) % 7
    cur = s_d + timedelta(days=offset)
    seen: set[date] = set()
    out: list[PromptDateTenor] = []
    append = out.append
    while cur <= e_d:
        eff = _adjust_prompt_date_fast(cur, conv, opts, indexed)
        if eff not in seen:
            seen.add(eff)
            append(
                PromptDateTenor(
                    prompt_date=eff,
                    prompt_type=LMEPromptType.WEEKLY,
                    product_id=prod_id,
                    is_rolling=False,
                    calendar_id=cal_id,
                    as_of=as_of,
                )
            )
        cur += _SEVEN_DAYS
    return tuple(out)


def generate_monthly_prompts(
    reference_date: date,
    *,
    start_month_offset: int | None = None,
    end_month_offset: int | None = None,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> tuple[PromptDateTenor, ...]:
    """Generate third-Wednesday monthly prompts up to ``max_horizon_months``."""
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    lo_m = (
        cfg.weekly_horizon_months + 1
        if start_month_offset is None
        else start_month_offset
    )
    hi_m = cfg.max_horizon_months if end_month_offset is None else end_month_offset
    if hi_m > cfg.max_horizon_months:
        raise InvalidPromptHorizonError(
            f"Requested monthly prompt horizon {hi_m}M exceeds {cfg.max_horizon_months}M for {cfg.product_id}."
        )

    # Hoist options, override index, and helpers once before the monthly loop.
    opts = _adj_options(calendar, registry, as_of)
    indexed = _index_overrides(cfg, as_of)
    conv = cfg.prompt_convention
    prod_id = cfg.product_id
    cal_id = cfg.calendar_id
    nth_wd = ord_mod.nth_weekday

    base_ym = YearMonth.from_date(ref)
    seen: set[date] = set()
    out: list[PromptDateTenor] = []
    append = out.append
    for k in range(lo_m, hi_m + 1):
        ym = base_ym.offset(k)
        third_wed = nth_wd(ym, 2, 3)  # Wednesday=2, 3rd occurrence
        eff = _adjust_prompt_date_fast(third_wed, conv, opts, indexed)
        if eff not in seen:
            seen.add(eff)
            append(
                PromptDateTenor(
                    prompt_date=eff,
                    prompt_type=LMEPromptType.MONTHLY,
                    product_id=prod_id,
                    is_rolling=False,
                    calendar_id=cal_id,
                    as_of=as_of,
                )
            )
    return tuple(out)


def generate_lme_prompt_curve(
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
    max_months: int | None = None,
) -> tuple[PromptDateTenor, ...]:
    """Generate full deduplicated LME curve: Cash -> Tom -> Daily -> Weekly -> 3M -> Monthly."""
    cfg = _resolve_config(product_id, config, cycle)
    if max_months is not None:
        if max_months > cfg.max_horizon_months:
            raise InvalidPromptHorizonError(
                f"Requested horizon {max_months}M exceeds max {cfg.max_horizon_months}M."
            )
        cfg = replace(
            cfg,
            max_horizon_months=max_months,
            weekly_horizon_months=min(cfg.weekly_horizon_months, max_months),
            daily_horizon_months=min(cfg.daily_horizon_months, max_months),
        )

    # Resolve the shared daily/weekly boundary once instead of twice.
    daily_end = resolve_rolling_prompt(
        reference_date,
        months=cfg.daily_horizon_months,
        calendar=calendar,
        registry=registry,
        as_of=as_of,
        config=cfg,
    ).prompt_date

    tom = resolve_tom_prompt(
        reference_date, calendar=calendar, registry=registry, as_of=as_of, config=cfg
    )
    daily = generate_daily_prompts(
        reference_date,
        end_date=daily_end,
        calendar=calendar,
        registry=registry,
        as_of=as_of,
        config=cfg,
    )
    weekly = generate_weekly_prompts(
        reference_date,
        start_date=daily_end + _ONE_DAY,
        calendar=calendar,
        registry=registry,
        as_of=as_of,
        config=cfg,
    )
    monthly = generate_monthly_prompts(
        reference_date, calendar=calendar, registry=registry, as_of=as_of, config=cfg
    )

    # Deduplicate overlapping boundary dates preferring finer granularity.
    by_date: dict[date, PromptDateTenor] = {}
    for item in (tom, *daily, *weekly, *monthly):
        if item.prompt_date not in by_date:
            by_date[item.prompt_date] = item
    return tuple(by_date[d] for d in sorted(by_date))


def get_eligible_prompt_dates(reference_date: date, **options) -> tuple[date, ...]:
    return tuple(
        p.prompt_date for p in generate_lme_prompt_curve(reference_date, **options)
    )


def get_tradeable_prompt_dates(
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: Any = None,
    **options,
) -> tuple[date, ...]:
    all_dates = get_eligible_prompt_dates(
        reference_date, calendar=calendar, registry=registry, as_of=as_of, **options
    )
    if calendar is None and registry is None:
        return all_dates
    # Build options dict once instead of per date.
    opts = _adj_options(calendar, registry, as_of)
    return tuple(d for d in all_dates if _is_good_business_day_opts(d, opts))


def is_valid_lme_prompt(prompt_date: date, reference_date: date, **options) -> bool:
    d = _check_date(prompt_date, "prompt_date")
    # Eligible prompt dates are sorted; binary search avoids building a temporary set.
    dates = get_eligible_prompt_dates(reference_date, **options)
    idx = bisect_left(dates, d)
    return idx < len(dates) and dates[idx] == d


def get_prompt_horizon(
    reference_date: date,
    *,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> tuple[date, date]:
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    return (ref, cd.add_months(ref, cfg.max_horizon_months, end_of_month="clamp"))


def get_prompt_bucket(
    prompt_date: date,
    reference_date: date,
    *,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> LMEPromptType:
    d = _check_date(prompt_date, "prompt_date")
    ref = _check_date(reference_date)
    if d <= ref:
        raise InvalidPromptDateError(
            "Prompt date must follow reference_date for forward bucket classification."
        )
    cfg = _resolve_config(product_id, config, cycle)
    # Lazily compute horizon cutoffs so near-term prompts skip far-horizon add_months() calls.
    if d <= cd.add_months(ref, cfg.daily_horizon_months, end_of_month="clamp"):
        return LMEPromptType.DAILY
    if d <= cd.add_months(ref, cfg.weekly_horizon_months, end_of_month="clamp"):
        return LMEPromptType.WEEKLY
    if d <= cd.add_months(ref, cfg.max_horizon_months, end_of_month="clamp"):
        return LMEPromptType.MONTHLY
    raise InvalidPromptHorizonError(
        f"Prompt date {d.isoformat()} exceeds {cfg.max_horizon_months}M horizon."
    )


def resolve_prompt_override(
    prompt_date: date, *, config: LMEPromptConfig, as_of: Any = None
) -> PromptOverrideNotice | None:
    d = _check_date(prompt_date, "prompt_date")
    for ov in _visible_overrides(config, as_of):
        if ov.prompt_date == d:
            return ov
    return None


def explain_lme_prompt(
    prompt_date: date,
    reference_date: date,
    *,
    calendar: Any = None,
    registry: Any = None,
    as_of: datetime | UTCTimestamp | None = None,
    product_id: str | None = None,
    config: LMEPromptConfig | None = None,
    cycle: Any = None,
) -> dict[str, Any]:
    d = _check_date(prompt_date, "prompt_date")
    ref = _check_date(reference_date)
    cfg = _resolve_config(product_id, config, cycle)
    ov = resolve_prompt_override(d, config=cfg, as_of=as_of)
    valid = is_valid_lme_prompt(
        d, ref, calendar=calendar, registry=registry, as_of=as_of, config=cfg
    )
    bucket = None
    if valid and d > ref:
        try:
            bucket = get_prompt_bucket(d, ref, config=cfg).value
        except InvalidPromptHorizonError:
            bucket = None
    return {
        "prompt_date": d.isoformat(),
        "reference_date": ref.isoformat(),
        "product_id": cfg.product_id,
        "valid": valid,
        "bucket": bucket,
        "override": ov,
        "max_horizon_months": cfg.max_horizon_months,
        "as_of": None
        if as_of is None
        else (
            as_of.isoformat()
            if isinstance(as_of, UTCTimestamp)
            else UTCTimestamp(as_of).isoformat()
        ),
    }


__all__ = (
    "DEFAULT_LME_CONFIGS",
    "LMEPromptConfig",
    "PromptOverrideNotice",
    "adjust_lme_prompt_date",
    "explain_lme_prompt",
    "generate_daily_prompts",
    "generate_lme_prompt_curve",
    "generate_monthly_prompts",
    "generate_weekly_prompts",
    "get_eligible_prompt_dates",
    "get_prompt_bucket",
    "get_prompt_horizon",
    "get_tradeable_prompt_dates",
    "is_valid_lme_prompt",
    "resolve_cash_prompt",
    "resolve_prompt_override",
    "resolve_rolling_prompt",
    "resolve_three_month_prompt",
    "resolve_tom_prompt",
)
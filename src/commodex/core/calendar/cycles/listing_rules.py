"""Declarative, immutable contract listing and exclusion rule primitives."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from ..exceptions import InvalidListingRuleError
from ..types import UTCTimestamp
from .enums import ListingHorizonType

# Pre-validated immutable constants avoid per-instance frozenset allocations
# and allow O(1) identity fast-paths in _months_set().
_EMPTY_MONTHS: frozenset[int] = frozenset()
_QUARTERLY_MONTHS: frozenset[int] = frozenset({3, 6, 9, 12})
_ANNUAL_MONTHS: frozenset[int] = frozenset({12})
_PREVALIDATED_MONTH_SETS = (_EMPTY_MONTHS, _QUARTERLY_MONTHS, _ANNUAL_MONTHS)


def _pos_int(val: Any, label: str) -> int:
    if type(val) is not int or val <= 0:
        raise InvalidListingRuleError(f"{label} must be a positive integer, got {val!r}.")
    return val


def _months_set(values: Any, label: str = "months") -> frozenset[int]:
    if values is None:
        return _EMPTY_MONTHS
    # Fast path for module-level pre-validated constants (e.g., default quarterly/annual months).
    if values is _EMPTY_MONTHS or values is _QUARTERLY_MONTHS or values is _ANNUAL_MONTHS:
        return values
    out = values if type(values) is frozenset else frozenset(values)
    for m in out:
        if type(m) is not int or not 1 <= m <= 12:
            raise InvalidListingRuleError(f"{label} must contain integers in 1..12.")
    return out


class ListingRule:
    """Marker base class for immutable listing rules."""

    # Required so subclasses with @dataclass(slots=True) do not inherit a __dict__.
    __slots__ = ()


@dataclass(frozen=True, slots=True)
class ConsecutiveMonthRule(ListingRule):
    count: int
    include_current: bool = True
    rule_id: str | None = None

    def __post_init__(self) -> None:
        _pos_int(self.count, "ConsecutiveMonthRule.count")
        if type(self.include_current) is not bool:
            raise InvalidListingRuleError("include_current must be bool.")


@dataclass(frozen=True, slots=True)
class ConsecutiveDayRule(ListingRule):
    count: int
    business_days_only: bool = True
    rule_id: str | None = None

    def __post_init__(self) -> None:
        _pos_int(self.count, "ConsecutiveDayRule.count")
        if type(self.business_days_only) is not bool:
            raise InvalidListingRuleError("business_days_only must be bool.")


@dataclass(frozen=True, slots=True)
class ConsecutiveWeekRule(ListingRule):
    count: int
    rule_id: str | None = None

    def __post_init__(self) -> None:
        _pos_int(self.count, "ConsecutiveWeekRule.count")


@dataclass(frozen=True, slots=True)
class EligibleMonthRule(ListingRule):
    months: frozenset[int]
    count: int | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ms = _months_set(self.months, "EligibleMonthRule.months")
        if not ms:
            raise InvalidListingRuleError(
                "EligibleMonthRule requires at least one month."
            )
        if ms is not self.months:
            object.__setattr__(self, "months", ms)
        if self.count is not None:
            _pos_int(self.count, "EligibleMonthRule.count")


@dataclass(frozen=True, slots=True)
class QuarterlyCycleRule(ListingRule):
    months: frozenset[int] = _QUARTERLY_MONTHS
    years: int | None = None
    count: int | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ms = _months_set(self.months, "QuarterlyCycleRule.months")
        if not ms:
            raise InvalidListingRuleError(
                "QuarterlyCycleRule requires at least one cycle month."
            )
        if ms is not self.months:
            object.__setattr__(self, "months", ms)
        if self.years is not None:
            _pos_int(self.years, "QuarterlyCycleRule.years")
        if self.count is not None:
            _pos_int(self.count, "QuarterlyCycleRule.count")


@dataclass(frozen=True, slots=True)
class AnnualCycleRule(ListingRule):
    months: frozenset[int] = _ANNUAL_MONTHS
    years: int | None = None
    count: int | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ms = _months_set(self.months, "AnnualCycleRule.months")
        if not ms:
            raise InvalidListingRuleError(
                "AnnualCycleRule requires at least one month."
            )
        if ms is not self.months:
            object.__setattr__(self, "months", ms)
        if self.years is not None:
            _pos_int(self.years, "AnnualCycleRule.years")
        if self.count is not None:
            _pos_int(self.count, "AnnualCycleRule.count")


@dataclass(frozen=True, slots=True)
class SeasonalCycleRule(ListingRule):
    seasons: tuple[str, ...] = ("SUMMER", "WINTER")
    count: int | None = None
    years: int | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ss = tuple(str(s).strip().upper() for s in self.seasons)
        if not ss or any(not s for s in ss):
            raise InvalidListingRuleError(
                "SeasonalCycleRule requires non-empty season names."
            )
        object.__setattr__(self, "seasons", ss)


@dataclass(frozen=True, slots=True)
class SerialListingRule(ListingRule):
    count: int
    include_current: bool = True
    rule_id: str | None = None

    def __post_init__(self) -> None:
        _pos_int(self.count, "SerialListingRule.count")


@dataclass(frozen=True, slots=True)
class DeferredListingRule(ListingRule):
    months: frozenset[int]
    horizon_years: int | None = None
    count: int | None = None
    after_month_offset: int = 0
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ms = _months_set(self.months, "DeferredListingRule.months")
        if not ms:
            raise InvalidListingRuleError(
                "DeferredListingRule requires at least one deferred month."
            )
        if ms is not self.months:
            object.__setattr__(self, "months", ms)
        if self.horizon_years is None and self.count is None:
            raise InvalidListingRuleError(
                "DeferredListingRule requires horizon_years or count."
            )
        if self.horizon_years is not None:
            _pos_int(self.horizon_years, "DeferredListingRule.horizon_years")
        if self.count is not None:
            _pos_int(self.count, "DeferredListingRule.count")
        if type(self.after_month_offset) is not int or self.after_month_offset < 0:
            raise InvalidListingRuleError(
                "after_month_offset must be a non-negative integer."
            )


@dataclass(frozen=True, slots=True)
class HybridListingRule(ListingRule):
    rules: tuple[ListingRule, ...]
    rule_id: str | None = None

    def __post_init__(self) -> None:
        items = self.rules if type(self.rules) is tuple else tuple(self.rules)
        if not items or any(not isinstance(r, ListingRule) for r in items):
            raise InvalidListingRuleError(
                "HybridListingRule requires 1+ ListingRule instances."
            )
        if items is not self.rules:
            object.__setattr__(self, "rules", items)


@dataclass(frozen=True, slots=True)
class FixedHorizonRule(ListingRule):
    terminal_date: date
    eligible_months: frozenset[int] | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.terminal_date) is not date:
            raise InvalidListingRuleError(
                "FixedHorizonRule.terminal_date must be exact date."
            )
        if self.eligible_months is not None:
            ms = _months_set(self.eligible_months)
            if ms is not self.eligible_months:
                object.__setattr__(self, "eligible_months", ms)


@dataclass(frozen=True, slots=True)
class RollingHorizonRule(ListingRule):
    horizon_type: ListingHorizonType = ListingHorizonType.ELIGIBLE_CONTRACTS
    count: int | None = None
    years: int | None = None
    months: int | None = None
    days: int | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.horizon_type) is not ListingHorizonType:
            object.__setattr__(
                self, "horizon_type", ListingHorizonType.from_wire(self.horizon_type)
            )
        # Direct checks avoid generator allocation and dynamic getattr() loops.
        if (
            self.count is None
            and self.years is None
            and self.months is None
            and self.days is None
        ):
            raise InvalidListingRuleError(
                "RollingHorizonRule requires count, years, months, or days."
            )
        if self.count is not None:
            _pos_int(self.count, "RollingHorizonRule.count")
        if self.years is not None:
            _pos_int(self.years, "RollingHorizonRule.years")
        if self.months is not None:
            _pos_int(self.months, "RollingHorizonRule.months")
        if self.days is not None:
            _pos_int(self.days, "RollingHorizonRule.days")


@dataclass(frozen=True, slots=True)
class MaximumMaturityRule(ListingRule):
    max_months: int | None = None
    max_days: int | None = None
    terminal_date: date | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if (
            self.max_months is None
            and self.max_days is None
            and self.terminal_date is None
        ):
            raise InvalidListingRuleError(
                "MaximumMaturityRule requires max_months, max_days, or terminal_date."
            )
        if self.max_months is not None:
            _pos_int(self.max_months, "MaximumMaturityRule.max_months")
        if self.max_days is not None:
            _pos_int(self.max_days, "MaximumMaturityRule.max_days")
        if self.terminal_date is not None and type(self.terminal_date) is not date:
            raise InvalidListingRuleError(
                "MaximumMaturityRule.terminal_date must be exact date."
            )


@dataclass(frozen=True, slots=True)
class ListingAfterExpiryRule(ListingRule):
    """Triggers new forward maturity listings upon expiry of an anchor contract month."""

    trigger_month: int
    list_month: int | None = None
    years_forward: int = 1
    eligible_months: frozenset[int] | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        tm = _pos_int(self.trigger_month, "trigger_month")
        if not 1 <= tm <= 12:
            raise InvalidListingRuleError("trigger_month must lie in 1..12.")
        if self.list_month is not None and not (
            1 <= _pos_int(self.list_month, "list_month") <= 12
        ):
            raise InvalidListingRuleError("list_month must lie in 1..12.")
        _pos_int(self.years_forward, "years_forward")
        if self.eligible_months is not None:
            ms = _months_set(self.eligible_months)
            if ms is not self.eligible_months:
                object.__setattr__(self, "eligible_months", ms)


@dataclass(frozen=True, slots=True)
class AnnualListingEventRule(ListingRule):
    listing_month: int
    listing_day: int = 1
    years_forward: int = 3
    months: frozenset[int] | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        lm = _pos_int(self.listing_month, "listing_month")
        ld = _pos_int(self.listing_day, "listing_day")
        if not 1 <= lm <= 12 or not 1 <= ld <= 31:
            raise InvalidListingRuleError("AnnualListingEventRule date invalid.")
        _pos_int(self.years_forward, "years_forward")
        if self.months is not None:
            ms = _months_set(self.months)
            if ms is not self.months:
                object.__setattr__(self, "months", ms)


@dataclass(frozen=True, slots=True)
class ConditionalListingRule(ListingRule):
    condition_id: str
    rule: ListingRule
    otherwise: ListingRule | None = None
    active: bool = True
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.condition_id) is not str or not self.condition_id.strip():
            raise InvalidListingRuleError(
                "ConditionalListingRule requires condition_id."
            )
        if not isinstance(self.rule, ListingRule):
            raise InvalidListingRuleError(
                "ConditionalListingRule.rule must be a ListingRule."
            )
        if self.otherwise is not None and not isinstance(self.otherwise, ListingRule):
            raise InvalidListingRuleError(
                "ConditionalListingRule.otherwise must be ListingRule or None."
            )
        if type(self.active) is not bool:
            raise InvalidListingRuleError("ConditionalListingRule.active must be bool.")


@dataclass(frozen=True, slots=True)
class ExplicitListingRule(ListingRule):
    tenors: tuple[Any, ...]
    published_at: UTCTimestamp | None = None
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.tenors) is not tuple:
            object.__setattr__(self, "tenors", tuple(self.tenors))
        if self.published_at is not None and not isinstance(
            self.published_at, UTCTimestamp
        ):
            object.__setattr__(self, "published_at", UTCTimestamp(self.published_at))


@dataclass(frozen=True, slots=True)
class ExclusionRule(ListingRule):
    excluded_months: frozenset[int] = _EMPTY_MONTHS
    excluded_tenors: tuple[Any, ...] = ()
    effective_from: date | None = None
    effective_to: date | None = None
    reason: str = "excluded"
    rule_id: str | None = None

    def __post_init__(self) -> None:
        ms = _months_set(self.excluded_months, "excluded_months")
        if ms is not self.excluded_months:
            object.__setattr__(self, "excluded_months", ms)
        if type(self.excluded_tenors) is not tuple:
            object.__setattr__(self, "excluded_tenors", tuple(self.excluded_tenors))
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise InvalidListingRuleError(
                "ExclusionRule.effective_from must be exact date or None."
            )
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise InvalidListingRuleError(
                "ExclusionRule.effective_to must be exact date or None."
            )
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_from >= self.effective_to
        ):
            raise InvalidListingRuleError(
                "ExclusionRule effective window must satisfy effective_from < effective_to."
            )


@dataclass(frozen=True, slots=True)
class SuspensionRule(ListingRule):
    suspended_tenors: tuple[Any, ...] = ()
    effective_from: datetime | UTCTimestamp | None = None
    effective_to: datetime | UTCTimestamp | None = None
    reason: str = "suspended"
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.suspended_tenors) is not tuple:
            object.__setattr__(self, "suspended_tenors", tuple(self.suspended_tenors))
        # Direct checks avoid dynamic getattr() loop overhead.
        if self.effective_from is not None and not isinstance(
            self.effective_from, UTCTimestamp
        ):
            object.__setattr__(
                self, "effective_from", UTCTimestamp(self.effective_from)
            )
        if self.effective_to is not None and not isinstance(
            self.effective_to, UTCTimestamp
        ):
            object.__setattr__(self, "effective_to", UTCTimestamp(self.effective_to))


@dataclass(frozen=True, slots=True)
class DelistingRule(ListingRule):
    delisted_tenors: tuple[Any, ...] = ()
    delisted_at: datetime | UTCTimestamp | None = None
    reason: str = "delisted"
    rule_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.delisted_tenors) is not tuple:
            object.__setattr__(self, "delisted_tenors", tuple(self.delisted_tenors))
        if self.delisted_at is not None and not isinstance(
            self.delisted_at, UTCTimestamp
        ):
            object.__setattr__(self, "delisted_at", UTCTimestamp(self.delisted_at))


__all__ = (
    "AnnualCycleRule",
    "AnnualListingEventRule",
    "ConditionalListingRule",
    "ConsecutiveDayRule",
    "ConsecutiveMonthRule",
    "ConsecutiveWeekRule",
    "DeferredListingRule",
    "DelistingRule",
    "EligibleMonthRule",
    "ExclusionRule",
    "ExplicitListingRule",
    "FixedHorizonRule",
    "HybridListingRule",
    "ListingAfterExpiryRule",
    "ListingRule",
    "MaximumMaturityRule",
    "QuarterlyCycleRule",
    "RollingHorizonRule",
    "SeasonalCycleRule",
    "SerialListingRule",
    "SuspensionRule",
)
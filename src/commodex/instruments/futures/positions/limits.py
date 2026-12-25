"""Position limits checked against supplied levels.

The levels, exemptions and aggregation groups are all supplied: this module
compares holdings with them and reports headroom and breaches for the stated
rule version. It does not decide which accounts must legally be aggregated
and it does not grant exemptions.

Scopes:

* ``SPOT_MONTH``: per maturity, only while that maturity is in its spot
  period (from first notice, from the start of the expiry month, or a stated
  number of business or calendar days before the last trading day, through
  the last trading day), timed by the level's reference product.
* ``SINGLE_MONTH``: per maturity, at any time.
* ``ALL_MONTHS``: all maturities combined.

A level can cover several related products, each counted at a stated ratio
(a mini at 0.1 of the standard contract, say). Step-downs tighten the limit
as expiry approaches. Accountability levels are reported, not enforced.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ....core.calendar.business_days import subtract_business_days
from ..base import FuturesHolding, FuturesInstrument
from ..enums import LimitMeasure, LimitScope
from ..exceptions import FuturesValidationError
from ..identifiers import AccountId
from ..types import exact_decimal

__all__ = [
    "AggregationGroup",
    "AggregationMember",
    "LimitExemption",
    "LimitReport",
    "LimitResult",
    "PositionLimitLevel",
    "SpotPeriod",
    "StepDown",
    "evaluate_limits",
]


_BASES = ("business", "calendar")


def _days_before(last: date, days: int, basis: str, calendar) -> date:
    """``days`` business (or calendar) days before ``last``."""
    if basis == "calendar":
        return last - timedelta(days=days)
    return subtract_business_days(last, days, calendar) if days else last


def _whole(value, name) -> Decimal:
    value = exact_decimal(value, name)
    if value < 0:
        raise FuturesValidationError(f"{name} cannot be negative")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationMember:
    """A product counted under a level, at ``ratio`` standard contracts per contract."""

    product_id: str
    ratio: Decimal = Decimal(1)

    def __post_init__(self):
        object.__setattr__(self, "product_id", str(self.product_id))
        ratio = exact_decimal(self.ratio, "ratio")
        if ratio <= 0:
            raise FuturesValidationError("An aggregation ratio is positive")
        object.__setattr__(self, "ratio", ratio)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotPeriod:
    """When the spot month starts: ``first_notice``, ``expiry_month`` or ``days_before_last_trade``."""

    starts: str = "expiry_month"
    days: int | None = None
    basis: str = "business"  # how ``days`` are counted: business days (rulebook practice) or calendar days

    def __post_init__(self):
        if self.basis not in _BASES:
            raise FuturesValidationError(f"basis is one of {_BASES}")
        if self.starts not in ("first_notice", "expiry_month", "days_before_last_trade"):
            raise FuturesValidationError(f"Unknown spot period start {self.starts!r}")
        if (self.starts == "days_before_last_trade") != (self.days is not None):
            raise FuturesValidationError("days is given exactly when the spot period counts back from the last trade")

    def window(self, instrument: FuturesInstrument, calendar=None) -> tuple[date, date] | None:
        last = instrument.last_trading_date
        if last is None:
            return None
        if self.starts == "first_notice":
            start = instrument.first_notice_date
            if start is None:
                return None
        elif self.starts == "expiry_month":
            start = last.replace(day=1)
        else:
            start = _days_before(last, self.days, self.basis, calendar)
        return start, last


@dataclass(frozen=True, slots=True, kw_only=True)
class StepDown:
    """From ``days_before_last_trade`` days before the last trading day, the limit is ``limit``."""

    days_before_last_trade: int
    limit: Decimal
    basis: str = "business"

    def __post_init__(self):
        if self.basis not in _BASES:
            raise FuturesValidationError(f"basis is one of {_BASES}")
        if type(self.days_before_last_trade) is not int or self.days_before_last_trade < 0:
            raise FuturesValidationError("days_before_last_trade is a non-negative whole number")
        object.__setattr__(self, "limit", _whole(self.limit, "limit"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionLimitLevel:
    """One supplied limit: a rule version, a scope, the products it covers and its levels."""

    rule_id: str
    rule_version: str
    scope: LimitScope
    members: tuple[AggregationMember, ...]
    limit: Decimal
    accountability_level: Decimal | None = None
    measure: LimitMeasure = LimitMeasure.NET
    spot_period: SpotPeriod | None = None
    step_downs: tuple[StepDown, ...] = ()
    effective_from: date | None = None
    effective_to: date | None = None
    reference_product: str | None = None  # whose contract times the spot month and step-downs (first member)
    source: str = ""

    def __post_init__(self):
        object.__setattr__(self, "scope", LimitScope(self.scope))
        object.__setattr__(self, "measure", LimitMeasure(self.measure))
        members = tuple(AggregationMember(product_id=m) if isinstance(m, str) else m for m in self.members)
        if not members or len({m.product_id for m in members}) != len(members):
            raise FuturesValidationError("A limit covers at least one product, each once")
        object.__setattr__(self, "members", members)
        reference = str(self.reference_product) if self.reference_product is not None else members[0].product_id
        if reference not in {m.product_id for m in members}:
            raise FuturesValidationError(f"The reference product {reference} is not covered by the limit")
        object.__setattr__(self, "reference_product", reference)
        object.__setattr__(self, "limit", _whole(self.limit, "limit"))
        if self.accountability_level is not None:
            object.__setattr__(self, "accountability_level", _whole(self.accountability_level, "accountability_level"))
        if self.scope is LimitScope.SPOT_MONTH and self.spot_period is None:
            object.__setattr__(self, "spot_period", SpotPeriod())
        if self.step_downs and self.scope is LimitScope.ALL_MONTHS:
            raise FuturesValidationError("Step-downs apply to a single maturity, not to all months combined")
        object.__setattr__(self, "step_downs", tuple(sorted(self.step_downs,
                                                            key=lambda s: -s.days_before_last_trade)))
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise FuturesValidationError("A limit ends after it starts")

    def in_force(self, on: date) -> bool:
        return (self.effective_from is None or on >= self.effective_from) and \
            (self.effective_to is None or on <= self.effective_to)

    def ratio(self, product_id) -> Decimal | None:
        return next((m.ratio for m in self.members if m.product_id == str(product_id)), None)

    def base_limit(self, instrument: FuturesInstrument | None, on: date, calendar=None
                   ) -> tuple[Decimal, StepDown | None]:
        """The limit on ``on``, after any step-down for ``instrument``'s approaching expiry."""
        if instrument is None or instrument.last_trading_date is None:
            return self.limit, None
        applied = None
        for step in self.step_downs:
            if on >= _days_before(instrument.last_trading_date, step.days_before_last_trade, step.basis, calendar):
                applied = step
        return (applied.limit, applied) if applied else (self.limit, None)


@dataclass(frozen=True, slots=True, kw_only=True)
class LimitExemption:
    """A supplied exemption: extra contracts above a rule's limit for one account or group."""

    exemption_id: str
    owner: str  # account id or aggregation group id
    rule_id: str
    additional: Decimal
    scope: LimitScope | None = None  # None: every scope of the rule
    valid_from: date | None = None
    valid_to: date | None = None
    granted_by: str = ""  # who granted it (outside this library)

    def __post_init__(self):
        object.__setattr__(self, "additional", _whole(self.additional, "additional"))
        if self.scope is not None:
            object.__setattr__(self, "scope", LimitScope(self.scope))

    def applies(self, owner: str, level: PositionLimitLevel, on: date) -> bool:
        return (self.owner == owner and self.rule_id == level.rule_id
                and (self.scope is None or self.scope is level.scope)
                and (self.valid_from is None or on >= self.valid_from)
                and (self.valid_to is None or on <= self.valid_to))


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationGroup:
    """Accounts the caller says are held together. This library does not decide that."""

    group_id: str
    accounts: tuple[AccountId, ...]
    basis: str = ""

    def __post_init__(self):
        accounts = tuple(AccountId(a) for a in self.accounts)
        if not accounts:
            raise FuturesValidationError("An aggregation group has at least one account")
        object.__setattr__(self, "accounts", accounts)


@dataclass(frozen=True, slots=True, kw_only=True)
class LimitResult:
    rule_id: str
    rule_version: str
    scope: LimitScope
    owner: str
    maturity: str | None  # None for all months combined
    side: str  # "net", "long" or "short"
    position: Decimal  # in standard-contract equivalents
    base_limit: Decimal
    limit: Decimal  # after step-down and exemptions
    headroom: Decimal  # negative when breached
    breached: bool
    accountability_level: Decimal | None
    above_accountability: bool
    step_down: StepDown | None
    exemptions: tuple[str, ...]
    contributors: tuple[tuple[str, str, int], ...]  # (account, instrument, net contracts)
    timing_from: str | None = None  # the contract whose dates set the spot month and step-downs
    timing_fallback: bool = False  # True when the reference product's contract was not available


@dataclass(frozen=True, slots=True, kw_only=True)
class LimitReport:
    on: date
    results: tuple[LimitResult, ...]

    @property
    def breaches(self) -> tuple[LimitResult, ...]:
        return tuple(r for r in self.results if r.breached)

    @property
    def accountability(self) -> tuple[LimitResult, ...]:
        return tuple(r for r in self.results if r.above_accountability)

    def for_rule(self, rule_id: str, rule_version: str | None = None) -> tuple[LimitResult, ...]:
        return tuple(r for r in self.results
                     if r.rule_id == rule_id and (rule_version is None or r.rule_version == rule_version))


def _levels_in_force(levels, on, versions):
    chosen = {}
    for level in levels:
        if versions and level.rule_id in versions and level.rule_version != versions[level.rule_id]:
            continue
        if not level.in_force(on):
            continue
        key = (level.rule_id, level.scope)
        if key in chosen:
            raise FuturesValidationError(
                f"Rule {level.rule_id} ({level.scope.value}) has versions {chosen[key].rule_version} and "
                f"{level.rule_version} in force on {on}; state which version to evaluate")
        chosen[key] = level
    return list(chosen.values())


def _timing_instrument(level, maturity, members, references):
    """The reference product's contract for ``maturity``: supplied, else held, else the earliest-expiring held."""
    if maturity is None:
        return None, False
    for instrument in references:
        if str(instrument.product_id) == level.reference_product and instrument.maturity.name == maturity:
            return instrument, False
    held = [h.instrument for h, _ in members]
    for instrument in held:
        if str(instrument.product_id) == level.reference_product:
            return instrument, False
    return min(held, key=lambda i: i.last_trading_date or date.max), True


def evaluate_limits(holdings: Iterable[FuturesHolding], levels: Iterable[PositionLimitLevel], *, on: date,
                    exemptions: Iterable[LimitExemption] = (), groups: Iterable[AggregationGroup] = (),
                    rule_versions: Mapping[str, str] | None = None, calendar=None,
                    reference_instruments: Iterable[FuturesInstrument] = ()) -> LimitReport:
    """Headroom and breaches for every level in force on ``on``.

    Accounts in a supplied group are evaluated together under the group id;
    other accounts on their own. ``rule_versions`` pins a version per rule;
    two versions of one rule in force on the same day without a pin is an
    error rather than a guess.

    The spot month and step-downs of a maturity follow the level's reference
    product's contract, taken from ``reference_instruments`` or the holdings.
    When neither has it, the earliest-expiring contract held is used and the
    result is flagged ``timing_fallback``. Business days use ``calendar``
    (weekdays when omitted).
    """
    holdings = tuple(holdings)
    exemptions = tuple(exemptions)
    references = tuple(reference_instruments)
    owner_of = {}
    for group in groups:
        for account in group.accounts:
            if account in owner_of:
                raise FuturesValidationError(f"Account {account} is in more than one aggregation group")
            owner_of[account] = group.group_id
    results = []
    for level in _levels_in_force(tuple(levels), on, dict(rule_versions or {})):
        buckets = defaultdict(list)
        for holding in holdings:
            ratio = level.ratio(holding.instrument.product_id)
            if ratio is None or not (holding.long_contracts or holding.short_contracts):
                continue
            maturity = None if level.scope is LimitScope.ALL_MONTHS else holding.instrument.maturity.name
            owner = owner_of.get(holding.account_id, str(holding.account_id))
            buckets[(owner, maturity)].append((holding, ratio))
        for (owner, maturity), members in sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
            timing, fallback = _timing_instrument(level, maturity, members, references)
            if level.scope is LimitScope.SPOT_MONTH:
                window = level.spot_period.window(timing, calendar)
                if window is None or not window[0] <= on <= window[1]:
                    continue
            base, step = level.base_limit(timing, on, calendar)
            applied = tuple(e for e in exemptions if e.applies(owner, level, on))
            limit = base + sum((e.additional for e in applied), Decimal(0))
            long_ = sum((h.long_contracts * r for h, r in members), Decimal(0))
            short = sum((h.short_contracts * r for h, r in members), Decimal(0))
            sides = (("net", abs(long_ - short)),) if level.measure is LimitMeasure.NET else \
                (("long", long_), ("short", short))
            contributors = tuple(sorted((str(h.account_id), str(h.instrument.instrument_id), h.net_contracts)
                                        for h, _ in members))
            for side, position in sides:
                accountability = level.accountability_level
                results.append(LimitResult(
                    rule_id=level.rule_id, rule_version=level.rule_version, scope=level.scope, owner=owner,
                    maturity=maturity, side=side, position=position, base_limit=base, limit=limit,
                    headroom=limit - position, breached=position > limit, accountability_level=accountability,
                    above_accountability=accountability is not None and position > accountability,
                    step_down=step, exemptions=tuple(e.exemption_id for e in applied), contributors=contributors,
                    timing_from=str(timing.instrument_id) if timing is not None else None,
                    timing_fallback=fallback))
    return LimitReport(on=on, results=tuple(results))

"""Daily price limits: absolute and percentage bands, expansions, overrides and no-limit contracts.

A price limit restricts *trading*: it decides which prices may trade in the
next session around the prior settlement price. It never caps a payoff or a
settlement price unless the rule says so (``caps_settlement``). A contract
with no limit simply has no :class:`FuturesPriceLimits`; a temporary override
can widen, narrow or suspend the limits for a stated period.

After a session settles at the limit, many exchanges expand the band for the
next session; :meth:`FuturesPriceLimits.expansion_stage` works out the stage
from the supplied record of limit sessions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import pairwise

from ..exceptions import FuturesValidationError
from ..types import exact_decimal

__all__ = ["FuturesPriceLimits", "LimitCheck", "LimitOverride", "check_price", "check_trade"]


@dataclass(frozen=True, slots=True, kw_only=True)
class LimitCheck:
    """Whether a price is inside the band in force (``low``/``high`` are None when no limit applies)."""

    price: Decimal
    within: bool
    low: Decimal | None
    high: Decimal | None
    stage: int
    reason: str = ""

    def __bool__(self) -> bool:
        return self.within


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesPriceLimits:
    """Price limits around the prior settlement price.

    ``absolute_move`` is a fixed move in quoted units (0.30 USD/bu) and
    ``fraction`` a share of the prior settlement (0.07); with both, the
    narrower band applies unless ``use_wider``. After limit sessions the
    band expands by stage: ``expansions`` give each stage's absolute move,
    or ``expansion_factors`` multiply the normal move (1.5 for 150%), not
    both. ``spot_month_exempt`` lifts the limits in the expiring month;
    ``floor`` is an absolute lowest price (zero where negative prices are
    barred). ``overrides`` replace the limits for stated periods, and
    ``caps_settlement`` is set only where the rules also cap the settlement
    price at the limit.
    """

    absolute_move: Decimal | None = None
    fraction: Decimal | None = None
    expansions: tuple[Decimal, ...] = ()
    expansion_factors: tuple[Decimal, ...] = ()
    use_wider: bool = False
    spot_month_exempt: bool = False
    floor: Decimal | None = None
    overrides: tuple[LimitOverride, ...] = ()
    caps_settlement: bool = False
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        if self.absolute_move is None and self.fraction is None:
            raise FuturesValidationError("A price limit needs an absolute move or a fraction")
        if self.absolute_move is not None:
            object.__setattr__(self, "absolute_move",
                               exact_decimal(self.absolute_move, "absolute_move", positive=True, allow_zero=False))
        if self.fraction is not None:
            fraction = exact_decimal(self.fraction, "fraction", positive=True, allow_zero=False)
            if fraction >= 1:
                raise FuturesValidationError("A limit fraction is below 1")
            object.__setattr__(self, "fraction", fraction)
        if self.expansions and self.expansion_factors:
            raise FuturesValidationError("Expand by absolute moves or by factors, not both")
        stages = tuple(exact_decimal(v, "expansion", positive=True, allow_zero=False) for v in self.expansions)
        base = self.absolute_move or Decimal(0)
        if any(b <= a for a, b in zip((base, *stages), stages, strict=False)):
            raise FuturesValidationError("Expansion stages must widen the limit")
        object.__setattr__(self, "expansions", stages)
        factors = tuple(exact_decimal(v, "expansion factor", positive=True) for v in self.expansion_factors)
        if any(b <= a for a, b in zip((Decimal(1), *factors), factors, strict=False)):
            raise FuturesValidationError("Expansion factors must exceed 1 and widen at each stage")
        object.__setattr__(self, "expansion_factors", factors)
        if self.floor is not None:
            object.__setattr__(self, "floor", exact_decimal(self.floor, "floor"))
        overrides = tuple(sorted(self.overrides, key=lambda o: o.start))
        if not all(isinstance(o, LimitOverride) for o in overrides):
            raise FuturesValidationError("overrides are LimitOverride records")
        for a, b in pairwise(overrides):
            if b.start <= a.end:
                raise FuturesValidationError(f"Limit overrides overlap ({a.start} to {a.end}, {b.start} to {b.end})")
        object.__setattr__(self, "overrides", overrides)
        object.__setattr__(self, "notes", tuple(self.notes))

    @property
    def stages(self) -> int:
        """Number of expansion stages beyond the normal limit."""
        return len(self.expansions) or len(self.expansion_factors)

    def in_force(self, on: date | None = None) -> FuturesPriceLimits | None:
        """The limits in force on ``on``: an override's, None if suspended, else these."""
        if on is not None:
            for override in self.overrides:
                if override.start <= on <= override.end:
                    return override.limits
        return self

    def expansion_stage(self, limit_sessions: Sequence[bool]) -> int:
        """The stage for the next session given earlier sessions (oldest first; True = settled at the limit).

        Each consecutive limit session up to the most recent raises the
        stage by one, up to the last stage; any session off the limit resets
        it.
        """
        run = 0
        for hit in reversed(list(limit_sessions)):
            if not hit:
                break
            run += 1
        return min(run, self.stages)

    def move(self, prior_settlement, *, stage: int = 0) -> Decimal:
        """The permitted move from ``prior_settlement`` at expansion ``stage`` (0 is the normal limit)."""
        prior = exact_decimal(prior_settlement, "prior_settlement")
        if type(stage) is not int or not 0 <= stage <= self.stages:
            raise FuturesValidationError(f"Stage {stage} is not defined (0 to {self.stages})")
        if stage and self.expansions:
            return self.expansions[stage - 1]
        candidates = [m for m in (self.absolute_move,
                                  abs(prior) * self.fraction if self.fraction is not None else None) if m is not None]
        normal = max(candidates) if self.use_wider else min(candidates)
        return normal * self.expansion_factors[stage - 1] if stage else normal

    def band(self, prior_settlement, *, stage: int = 0) -> tuple[Decimal, Decimal]:
        """``(lowest, highest)`` price permitted in the next session."""
        prior = exact_decimal(prior_settlement, "prior_settlement")
        move = self.move(prior, stage=stage)
        low = prior - move
        if self.floor is not None:
            low = max(low, self.floor)
        return low, prior + move

    def within(self, price, prior_settlement, *, stage: int = 0) -> bool:
        low, high = self.band(prior_settlement, stage=stage)
        return low <= exact_decimal(price, "price") <= high

    def check(self, price, prior_settlement, *, on: date | None = None, stage: int = 0,
              spot_month: bool = False) -> LimitCheck:
        """Whether ``price`` may trade on ``on``, with the band and the reason."""
        return check_price(self, price, prior_settlement, on=on, stage=stage, spot_month=spot_month)

    def settlement_price(self, price, prior_settlement, *, on: date | None = None, stage: int = 0) -> Decimal:
        """The settlement price: unchanged, unless the rules cap settlement at the limit."""
        value = exact_decimal(price, "price")
        limits = self.in_force(on)
        if limits is None or not limits.caps_settlement:
            return value
        low, high = limits.band(prior_settlement, stage=min(stage, limits.stages))
        return min(max(value, low), high)


@dataclass(frozen=True, slots=True, kw_only=True)
class LimitOverride:
    """Temporary limits from ``start`` to ``end`` (inclusive): replacement ``limits``, or none at all.

    ``limits=None`` suspends limits for the period (``suspended`` must then
    be True, so a missing value is never read as a suspension).
    """

    start: date
    end: date
    limits: FuturesPriceLimits | None = None
    suspended: bool = False
    reason: str = ""

    def __post_init__(self):
        if type(self.start) is not date or type(self.end) is not date or self.end < self.start:
            raise FuturesValidationError("An override runs from a start date to an end date")
        if (self.limits is None) != self.suspended:
            raise FuturesValidationError("An override gives replacement limits, or suspends limits (not both)")
        if self.limits is not None:
            if not isinstance(self.limits, FuturesPriceLimits):
                raise FuturesValidationError("Override limits are FuturesPriceLimits")
            if self.limits.overrides:
                raise FuturesValidationError("Override limits cannot carry overrides of their own")


def check_price(limits: FuturesPriceLimits | None, price, prior_settlement, *, on: date | None = None,
                stage: int = 0, spot_month: bool = False) -> LimitCheck:
    """Whether ``price`` may trade, for a contract with ``limits`` (None means no limit)."""
    value = exact_decimal(price, "price")
    if limits is None:
        return LimitCheck(price=value, within=True, low=None, high=None, stage=0, reason="no price limit")
    active = limits.in_force(on)
    if active is None:
        return LimitCheck(price=value, within=True, low=None, high=None, stage=0, reason="limits suspended")
    if spot_month and active.spot_month_exempt:
        return LimitCheck(price=value, within=True, low=None, high=None, stage=0, reason="spot month is exempt")
    stage = min(stage, active.stages)
    low, high = active.band(prior_settlement, stage=stage)
    within = low <= value <= high
    reason = "" if within else f"{value} is outside {low} to {high} (stage {stage})"
    return LimitCheck(price=value, within=within, low=low, high=high, stage=stage, reason=reason)


def check_trade(trade, prior_settlement, *, stage: int = 0, spot_month: bool = False) -> LimitCheck:
    """Whether a FuturesTrade's price was permitted on its trade date (the contract's own limits)."""
    return check_price(trade.instrument.price_limits, trade.price, prior_settlement, on=trade.trade_date,
                       stage=stage, spot_month=spot_month)

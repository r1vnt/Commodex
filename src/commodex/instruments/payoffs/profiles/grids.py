"""Exact driver grids, including the contractual levels a payoff's shape changes at.

Sampling a piecewise-linear payoff at every strike, cap, floor or barrier and
anywhere else in between makes the profile exact between its points. The
levels are read from the payoff definition itself (and from strategy legs), so
a collar is sampled at both its floor and its cap without being told.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal

from .types import PayoffProfileError, ProfileAxis, _exact

__all__ = ["BREAKPOINT_FIELDS", "breakpoints_of", "linear_grid", "profile_grid"]

#: Field names (as regular expression fragments) holding a level where a payoff's slope may change.
BREAKPOINT_FIELDS = ("strike", "cap", "floor", "barrier", "trigger", "threshold", "knock", "attachment",
                     "exhaustion", "boundary", "limit_price", "level")
_PATTERN = re.compile("|".join(BREAKPOINT_FIELDS))
# Operational settings that share those words but are not levels of the underlying.
_SKIP = re.compile(r"(^|_)(id|count|version|multiplier|quantity|weight|rounding|exercise|tolerance|"
                   r"precision|notice|days|percent|pct|ratio)s?($|_)")


def linear_grid(lower, upper, steps: int) -> tuple[Decimal, ...]:
    """``steps + 1`` exact, evenly spaced values from ``lower`` to ``upper``."""
    low, high = _exact(lower, "lower"), _exact(upper, "upper")
    if type(steps) is not int or steps < 1:
        raise PayoffProfileError("A grid needs at least one step")
    if low >= high:
        raise PayoffProfileError("The grid's lower bound must be below its upper bound")
    width = high - low
    return tuple(low + width * Decimal(i) / Decimal(steps) for i in range(steps)) + (high,)


def breakpoints_of(payoff, *, _depth: int = 0, _seen: set | None = None) -> tuple[Decimal, ...]:
    """Contractual levels found on ``payoff`` and its legs or components, sorted and distinct."""
    seen = _seen if _seen is not None else set()
    if _depth > 6 or id(payoff) in seen:
        return ()
    seen.add(id(payoff))
    found: set[Decimal] = set()
    for name, value in _items(payoff):
        if isinstance(value, Decimal) or (isinstance(value, int) and not isinstance(value, bool)):
            if _PATTERN.search(name) and not _SKIP.search(name) and Decimal(value).is_finite():
                found.add(Decimal(value))
        elif isinstance(value, (tuple, list)):
            for item in value:
                if isinstance(item, Decimal) and _PATTERN.search(name):
                    found.add(item)
                elif dataclasses.is_dataclass(item):
                    found.update(breakpoints_of(item, _depth=_depth + 1, _seen=seen))
        elif dataclasses.is_dataclass(value) and not isinstance(value, type):
            found.update(breakpoints_of(value, _depth=_depth + 1, _seen=seen))
        elif isinstance(value, Mapping) and name in ("parameters",):
            for key, item in value.items():
                if isinstance(item, Decimal) and _PATTERN.search(str(key)):
                    found.add(item)
    return tuple(sorted(found))


def _items(payoff) -> Iterable[tuple[str, object]]:
    if dataclasses.is_dataclass(payoff) and not isinstance(payoff, type):
        for f in dataclasses.fields(payoff):
            yield f.name, getattr(payoff, f.name, None)


def profile_grid(axis: ProfileAxis, lower, upper, *, steps: int = 20,
                 breakpoints: Iterable = (), values: Iterable = ()) -> tuple[Decimal, ...]:
    """The sorted union of an even grid, the breakpoints inside the range and any explicit values."""
    low, high = _exact(lower, "lower"), _exact(upper, "upper")
    axis.check(low)
    axis.check(high)
    grid = set(linear_grid(low, high, steps))
    grid.update(b for b in (_exact(v, "breakpoint") for v in breakpoints) if low <= b <= high)
    for value in values:
        exact = _exact(value, "value")
        axis.check(exact)
        grid.add(exact)
    return tuple(sorted(grid))

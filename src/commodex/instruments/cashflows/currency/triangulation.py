"""FX conversion paths, cross rates and consistency checks over sets of fixings.

:func:`~.fx.resolve_fx_conversion` triangulates internally when it converts an
amount. These helpers expose the same path logic on its own, so callers can:

* check before converting whether a path exists (:func:`find_conversion_path`);
* quote a cross rate with its audit legs (:func:`cross_rate`, :func:`cross_rate_matrix`);
* test raw fixings from different sources for triangular consistency
  (:func:`check_triangular_consistency`). :class:`~commodex.core.units.currencies.FXRateSet`
  already rejects contradictions inside one snapshot; this reports them across
  snapshots without raising.

Paths are shortest first, and ties are broken by currency code, so the same
fixings always produce the same path.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ....core.units.currencies import FXFixing, FXRateSet
from ..exceptions import InvalidFXConversionError
from ..identifiers import CurrencyCode
from .fx import TriangulationLeg, _apply_legs_exact

__all__ = [
    "CrossRate",
    "TriangularInconsistency",
    "check_triangular_consistency",
    "cross_rate",
    "cross_rate_matrix",
    "find_conversion_path",
    "path_rate",
]

_ONE = Decimal("1")


def _fixings(source: Iterable[FXFixing] | FXRateSet) -> tuple[FXFixing, ...]:
    items = tuple(source.fixings if isinstance(source, FXRateSet) else source)
    for f in items:
        if not isinstance(f, FXFixing):
            raise TypeError(f"Expected FXFixing, got {type(f).__name__}")
    return items


def _edges(fixings: Sequence[FXFixing], allow_inverse: bool) -> dict[CurrencyCode, list[TriangulationLeg]]:
    adj: dict[CurrencyCode, list[TriangulationLeg]] = {}
    for f in fixings:
        b, q = CurrencyCode(f.base), CurrencyCode(f.quote)
        adj.setdefault(b, []).append(TriangulationLeg(from_currency=b, to_currency=q, fixing=f, inverted=False))
        if allow_inverse:
            adj.setdefault(q, []).append(TriangulationLeg(from_currency=q, to_currency=b, fixing=f, inverted=True))
    for legs in adj.values():
        # direct before inverse, then by destination, so the choice is stable
        legs.sort(key=lambda leg: (str(leg.to_currency), leg.inverted))
    return adj


def _shortest(
    adj: Mapping[CurrencyCode, list[TriangulationLeg]],
    source: CurrencyCode,
    target: CurrencyCode,
    max_legs: int | None,
) -> tuple[TriangulationLeg, ...] | None:
    visited = {source}
    queue: deque[tuple[CurrencyCode, tuple[TriangulationLeg, ...]]] = deque([(source, ())])
    while queue:
        node, path = queue.popleft()
        if max_legs is not None and len(path) >= max_legs:
            continue
        for leg in adj.get(node, ()):
            if leg.to_currency in visited:
                continue
            nxt = (*path, leg)
            if leg.to_currency == target:
                return nxt
            visited.add(leg.to_currency)
            queue.append((leg.to_currency, nxt))
    return None


def find_conversion_path(
    fixings: Iterable[FXFixing] | FXRateSet,
    source: CurrencyCode | str,
    target: CurrencyCode | str,
    *,
    allow_inverse: bool = True,
    pivot: CurrencyCode | str | None = None,
    max_legs: int | None = None,
    required: bool = True,
) -> tuple[TriangulationLeg, ...] | None:
    """Shortest chain of fixings converting ``source`` into ``target``.

    With ``pivot`` the path must be ``source -> pivot -> target``, each leg
    direct or inverse. Same currency returns ``()``. When no path exists this
    raises :class:`InvalidFXConversionError`, or returns None if ``required`` is False.
    """
    src, dst = CurrencyCode(str(source)), CurrencyCode(str(target))
    if src == dst:
        return ()
    if max_legs is not None and max_legs < 1:
        raise ValueError("max_legs must be at least 1")
    adj = _edges(_fixings(fixings), allow_inverse)
    p = CurrencyCode(str(pivot)) if pivot is not None else None
    if p is not None and p not in (src, dst):
        first, second = _shortest(adj, src, p, 1), _shortest(adj, p, dst, 1)
        path = first + second if first and second else None
    else:
        path = _shortest(adj, src, dst, max_legs)
    if path is None and required:
        via = f" via {pivot}" if pivot is not None else ""
        raise InvalidFXConversionError(f"No FX conversion path from {src} to {dst}{via}")
    return path


def path_rate(legs: Sequence[TriangulationLeg]) -> Decimal:
    """Units of the last currency per one unit of the first, along ``legs``.

    Direct rates are multiplied before inverse rates divide, like the
    conversion engine, so the result matches what a conversion would apply.
    """
    if not legs:
        return _ONE
    for a, b in zip(legs, legs[1:]):
        if a.to_currency != b.from_currency:
            raise InvalidFXConversionError("Triangulation legs are not chained")
    return _apply_legs_exact(_ONE, tuple(legs))[1]


@dataclass(frozen=True, slots=True)
class CrossRate:
    """``1 base = rate quote``, with the fixings it was derived from."""

    base: CurrencyCode
    quote: CurrencyCode
    rate: Decimal
    legs: tuple[TriangulationLeg, ...]

    @property
    def is_direct(self) -> bool:
        return len(self.legs) == 1 and not self.legs[0].inverted

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(leg.fixing.source for leg in self.legs))


def cross_rate(
    fixings: Iterable[FXFixing] | FXRateSet,
    base: CurrencyCode | str,
    quote: CurrencyCode | str,
    *,
    allow_inverse: bool = True,
    pivot: CurrencyCode | str | None = None,
) -> CrossRate:
    """The rate for ``base/quote`` along the shortest available path."""
    legs = find_conversion_path(fixings, base, quote, allow_inverse=allow_inverse, pivot=pivot)
    assert legs is not None
    return CrossRate(CurrencyCode(str(base)), CurrencyCode(str(quote)), path_rate(legs), legs)


def cross_rate_matrix(
    fixings: Iterable[FXFixing] | FXRateSet,
    currencies: Sequence[CurrencyCode | str] | None = None,
) -> Mapping[tuple[CurrencyCode, CurrencyCode], Decimal]:
    """Every reachable ``(base, quote)`` rate among ``currencies`` (default: all in the fixings).

    Unreachable pairs are left out rather than guessed. The diagonal is omitted.
    """
    items = _fixings(fixings)
    ccys = (
        sorted({CurrencyCode(c) for f in items for c in (f.base, f.quote)}, key=str)
        if currencies is None else [CurrencyCode(str(c)) for c in currencies]
    )
    adj = _edges(items, True)
    out: dict[tuple[CurrencyCode, CurrencyCode], Decimal] = {}
    for b in ccys:
        for q in ccys:
            if b == q:
                continue
            path = _shortest(adj, b, q, None)
            if path is not None:
                out[(b, q)] = path_rate(path)
    return MappingProxyType(out)


@dataclass(frozen=True, slots=True)
class TriangularInconsistency:
    """A direct fixing that disagrees with a two-leg cross through ``via``."""

    base: CurrencyCode
    quote: CurrencyCode
    via: CurrencyCode
    direct_rate: Decimal
    implied_rate: Decimal
    relative_difference: Decimal
    direct_fixing: FXFixing
    cross_legs: tuple[TriangulationLeg, TriangulationLeg]


def check_triangular_consistency(
    fixings: Iterable[FXFixing] | FXRateSet,
    *,
    tolerance: Decimal | str = Decimal("0.0001"),
) -> tuple[TriangularInconsistency, ...]:
    """Each direct fixing whose two-leg cross differs by more than ``tolerance`` (relative).

    Useful before building a rate set from several providers: a gap above a few
    basis points usually means stale or mismatched data. Each triangle is
    reported once per direct fixing, sorted by pair then pivot.
    """
    tol = Decimal(str(tolerance))
    if tol < 0:
        raise ValueError("tolerance must be non-negative")
    items = _fixings(fixings)
    adj = _edges(items, True)
    found: list[TriangularInconsistency] = []
    for f in items:
        b, q = CurrencyCode(f.base), CurrencyCode(f.quote)
        for first in adj.get(b, ()):
            via = first.to_currency
            if via == q or first.fixing is f:
                continue
            for second in adj.get(via, ()):
                if second.to_currency != q or second.fixing is f:
                    continue
                implied = path_rate((first, second))
                diff = abs(implied - f.rate) / f.rate
                if diff > tol:
                    found.append(TriangularInconsistency(b, q, via, f.rate, implied, diff, f, (first, second)))
    found.sort(key=lambda x: (str(x.base), str(x.quote), str(x.via), x.direct_fixing.source))
    return tuple(found)

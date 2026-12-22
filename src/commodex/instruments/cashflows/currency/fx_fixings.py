"""A pool of published FX fixings, and strict selection against contractual requirements.

Contracts name a fixing precisely: a date, usually a source (e.g. "WMR 4pm"),
a tenor and a methodology. :class:`FXFixingPool` holds everything published
and hands back only fixings that meet an :class:`~.fx.FXFixingRequirement`
exactly. It never substitutes the latest available rate, a neighbouring date
or another source. When nothing matches, the answer is "pending", not a guess.

Matching uses the same rules as :func:`~.fx.resolve_fx_conversion`, so a fixing
selected here is one the conversion engine will accept.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timezone
from types import MappingProxyType

from ....core.units.currencies import FXFixing, FXRateSet
from ..exceptions import InvalidFXConversionError
from ..identifiers import CurrencyCode
from .fx import FXFixingRequirement, _validate_fixing_matches_requirement
from .triangulation import find_conversion_path

__all__ = [
    "FXFixingPool",
    "PendingFixing",
    "fixing_date",
    "pending_fixings",
]

_GroupKey = tuple[str, object, str, str]


def fixing_date(fixing: FXFixing) -> date:
    """The UTC calendar date of a fixing, as the conversion engine compares it."""
    return fixing.timestamp.astimezone(timezone.utc).date()


def _group_key(f: FXFixing) -> _GroupKey:
    return (f.source, f.timestamp, f.tenor, f.methodology)


@dataclass(frozen=True)
class FXFixingPool:
    """Immutable collection of published fixings.

    Exact duplicates (same pair, source, timestamp, tenor, methodology) are
    rejected when their rates differ, since one of them must be wrong, and
    collapsed when they agree.
    """

    fixings: tuple[FXFixing, ...] = ()

    def __post_init__(self) -> None:
        seen: dict[tuple, FXFixing] = {}
        for f in self.fixings:
            if not isinstance(f, FXFixing):
                raise TypeError(f"Expected FXFixing, got {type(f).__name__}")
            key = (f.base, f.quote, *_group_key(f))
            prior = seen.get(key)
            if prior is not None and prior.rate != f.rate:
                raise InvalidFXConversionError(
                    f"Conflicting {f.base}/{f.quote} fixings from {f.source} at {f.timestamp.isoformat()}"
                )
            seen.setdefault(key, f)
        ordered = sorted(seen.values(), key=lambda f: (f.timestamp, f.source, f.base, f.quote, f.tenor, f.methodology))
        object.__setattr__(self, "fixings", tuple(ordered))

    def __len__(self) -> int:
        return len(self.fixings)

    def with_fixings(self, fixings: Iterable[FXFixing]) -> FXFixingPool:
        """A new pool with ``fixings`` added."""
        return FXFixingPool(self.fixings + tuple(fixings))

    def matching(self, requirement: FXFixingRequirement) -> tuple[FXFixing, ...]:
        """Every fixing that meets the requirement's date, source, tenor and methodology.

        The currency pair is not checked here; see :meth:`select` and :meth:`rate_set_for`.
        """
        out = []
        for f in self.fixings:
            try:
                _validate_fixing_matches_requirement(f, requirement)
            except InvalidFXConversionError:
                continue
            out.append(f)
        return tuple(out)

    def select(self, requirement: FXFixingRequirement) -> FXFixing | None:
        """The one direct (or, if allowed, inverse) fixing for the requirement's pair.

        Returns None when none is published. Raises when several qualify
        (e.g. two sources and the contract names neither), because picking one
        would be arbitrary. A direct fixing wins over an inverse one.
        """
        src = str(requirement.source_major_currency)
        dst = str(requirement.target_currency)
        candidates = self.matching(requirement)
        direct = [f for f in candidates if f.base == src and f.quote == dst]
        inverse = [f for f in candidates if f.base == dst and f.quote == src] if requirement.allow_inverse else []
        for group in (direct, inverse):
            if len(group) > 1:
                raise InvalidFXConversionError(
                    f"{len(group)} fixings qualify for {src}->{dst} on {requirement.conversion_date.isoformat()} "
                    f"({', '.join(sorted({f.source for f in group}))}); the contract must name a source"
                )
            if group:
                return group[0]
        return None

    def rate_set_for(self, requirement: FXFixingRequirement) -> FXRateSet | None:
        """A coherent snapshot from which the requirement's pair can be converted.

        Considers each group of matching fixings sharing source, timestamp,
        tenor and methodology. Returns the one group with a path from source to
        target (honouring ``allow_inverse``, ``allow_triangulation`` and any
        pivot), None if no group has one, and raises if several do.
        """
        src, dst = requirement.source_major_currency, requirement.target_currency
        groups: dict[_GroupKey, list[FXFixing]] = {}
        for f in self.matching(requirement):
            groups.setdefault(_group_key(f), []).append(f)
        usable: list[list[FXFixing]] = []
        for members in groups.values():
            path = find_conversion_path(
                members, src, dst,
                allow_inverse=requirement.allow_inverse,
                pivot=requirement.triangulation_pivot,
                max_legs=None if requirement.allow_triangulation else 1,
                required=False,
            )
            if path is not None:
                usable.append(members)
        if len(usable) > 1:
            raise InvalidFXConversionError(
                f"Several fixing snapshots can convert {src}->{dst} on {requirement.conversion_date.isoformat()} "
                f"({', '.join(sorted({g[0].source for g in usable}))}); the contract must name a source"
            )
        if not usable:
            return None
        members = usable[0]
        return FXRateSet(members, as_of=max(f.timestamp for f in members))

    def dates_for(self, base: CurrencyCode | str, quote: CurrencyCode | str) -> tuple[date, ...]:
        """UTC dates on which ``base/quote`` or its inverse was published."""
        pair = {str(CurrencyCode(str(base))), str(CurrencyCode(str(quote)))}
        return tuple(sorted({fixing_date(f) for f in self.fixings if {f.base, f.quote} == pair}))

    def by_pair(self) -> Mapping[str, tuple[FXFixing, ...]]:
        """Fixings grouped by ``"BASE/QUOTE"`` label, in time order."""
        out: dict[str, list[FXFixing]] = {}
        for f in self.fixings:
            out.setdefault(f"{f.base}/{f.quote}", []).append(f)
        return MappingProxyType({k: tuple(out[k]) for k in sorted(out)})


@dataclass(frozen=True, slots=True)
class PendingFixing:
    """A requirement the pool cannot yet satisfy."""

    requirement: FXFixingRequirement
    reason: str

    @property
    def label(self) -> str:
        r = self.requirement
        return f"fx_fixing:{r.source_major_currency}->{r.target_currency}@{r.conversion_date.isoformat()}"


def pending_fixings(
    requirements: Iterable[FXFixingRequirement],
    pool: FXFixingPool,
) -> tuple[PendingFixing, ...]:
    """Requirements with no usable fixing in ``pool``, de-duplicated by pair and date.

    Same-currency requirements never need a fixing. An ambiguous pool is
    reported as pending with the ambiguity as the reason, rather than raising.
    """
    out: dict[str, PendingFixing] = {}
    for req in requirements:
        if not isinstance(req, FXFixingRequirement):
            raise TypeError(f"Expected FXFixingRequirement, got {type(req).__name__}")
        if req.source_major_currency == req.target_currency:
            continue
        try:
            ok = pool.rate_set_for(req) is not None
            reason = "No published fixing matches the contractual requirement"
        except InvalidFXConversionError as exc:
            ok, reason = False, str(exc)
        if not ok:
            pending = PendingFixing(req, reason)
            out.setdefault(pending.label, pending)
    return tuple(out[k] for k in sorted(out))

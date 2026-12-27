"""Normalisation of benchmarks, units, frequencies and party roles.

Each function turns a supplied spelling into one canonical form, or refuses.
Nothing is guessed:

* ``normalise_benchmark``: a ``BenchmarkReference``, a mapping of its fields,
  or an id string, with ``currency`` and ``unit`` supplied separately. Ids are
  stripped of surrounding whitespace; their case is kept, because benchmark
  ids are case-sensitive codes.
* ``normalise_unit``: ``"barrels"`` → ``bbl`` (shared with every family).
* ``normalise_frequency``: ``"Monthly"``, ``"M"``, ``"1M"``, ``"semi-annual"``
  → a :class:`ScheduleFrequency`. Seasonal and custom schedules are built
  explicitly, not from a spelling.
* ``normalise_role``: ``"Fixed Payer"``, ``"fixed-payer"`` → ``PartyRole.FIXED_PAYER``.
  ``"buy"`` and ``"sell"`` are refused: a swap has no single direction, so the
  caller must say which leg's payer it means.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from ..base.parties import PartyRole
from ..base.references import BenchmarkReference
from ..base.support.units import UNIT_ALIASES
from ..base.support.units import normalise_unit as _normalise_unit
from ..cashflows.schedules.frequencies import ScheduleFrequency
from .exceptions import SwapValidationError

__all__ = [
    "FREQUENCY_ALIASES",
    "ROLE_ALIASES",
    "UNIT_ALIASES",
    "normalise_benchmark",
    "normalise_frequency",
    "normalise_role",
    "normalise_unit",
]

FREQUENCY_ALIASES: Mapping[str, ScheduleFrequency] = MappingProxyType({
    "d": ScheduleFrequency.DAILY, "1d": ScheduleFrequency.DAILY, "day": ScheduleFrequency.DAILY,
    "w": ScheduleFrequency.WEEKLY, "1w": ScheduleFrequency.WEEKLY, "week": ScheduleFrequency.WEEKLY,
    "2w": ScheduleFrequency.BIWEEKLY, "fortnightly": ScheduleFrequency.BIWEEKLY,
    "m": ScheduleFrequency.MONTHLY, "1m": ScheduleFrequency.MONTHLY, "month": ScheduleFrequency.MONTHLY,
    "2m": ScheduleFrequency.BIMONTHLY,
    "q": ScheduleFrequency.QUARTERLY, "3m": ScheduleFrequency.QUARTERLY, "quarter": ScheduleFrequency.QUARTERLY,
    "s": ScheduleFrequency.SEMI_ANNUAL, "6m": ScheduleFrequency.SEMI_ANNUAL, "semiannual": ScheduleFrequency.SEMI_ANNUAL,
    "semi_annually": ScheduleFrequency.SEMI_ANNUAL, "half_yearly": ScheduleFrequency.SEMI_ANNUAL,
    "a": ScheduleFrequency.ANNUAL, "y": ScheduleFrequency.ANNUAL, "1y": ScheduleFrequency.ANNUAL,
    "12m": ScheduleFrequency.ANNUAL, "annually": ScheduleFrequency.ANNUAL, "yearly": ScheduleFrequency.ANNUAL,
    "year": ScheduleFrequency.ANNUAL, "bullet": ScheduleFrequency.ONCE, "single": ScheduleFrequency.ONCE,
})

ROLE_ALIASES: Mapping[str, PartyRole] = MappingProxyType({
    "fixed_price_payer": PartyRole.FIXED_PAYER, "fixed_rate_payer": PartyRole.FIXED_PAYER,
    "float_payer": PartyRole.FLOATING_PAYER, "floating_price_payer": PartyRole.FLOATING_PAYER,
    "pay": PartyRole.PAYER, "receive": PartyRole.RECEIVER, "producer": PartyRole.SUPPLIER,
    "generator": PartyRole.SUPPLIER, "consumer": PartyRole.OFFTAKER, "ccp": PartyRole.CENTRAL_COUNTERPARTY,
})

_DIRECTIONS = frozenset({"buy", "sell", "buyer_of_swap", "long", "short"})


def normalise_unit(unit: str) -> str:
    """The canonical spelling of a unit; an unknown spelling is returned stripped but otherwise unchanged."""
    return _normalise_unit(unit, error=SwapValidationError)


def _token(text, what: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise SwapValidationError(f"A {what} is a non-empty string")
    return "_".join(text.strip().lower().replace("-", " ").split())


def normalise_frequency(value) -> ScheduleFrequency:
    """A :class:`ScheduleFrequency` from its value or a common spelling."""
    if isinstance(value, ScheduleFrequency):
        return value
    token = _token(value, "frequency")
    try:
        return ScheduleFrequency(token)
    except ValueError:
        pass
    if token in FREQUENCY_ALIASES:
        return FREQUENCY_ALIASES[token]
    raise SwapValidationError(f"Unknown schedule frequency {value!r}; seasonal and custom schedules are built "
                              "explicitly")


def normalise_role(value) -> PartyRole:
    """A :class:`PartyRole` from its value or a common spelling; ``buy`` and ``sell`` are refused."""
    if isinstance(value, PartyRole):
        return value
    token = _token(value, "party role")
    if token in _DIRECTIONS:
        raise SwapValidationError(f"{value!r} is a direction, not a role: a swap leg names its payer and receiver, "
                                  "for example fixed_payer or floating_payer")
    try:
        return PartyRole(token)
    except ValueError:
        pass
    if token in ROLE_ALIASES:
        return ROLE_ALIASES[token]
    raise SwapValidationError(f"Unknown party role {value!r}")


_BENCHMARK_FIELDS = frozenset(BenchmarkReference.__dataclass_fields__)


def normalise_benchmark(value, *, currency: str | None = None, unit: str | None = None) -> BenchmarkReference:
    """A :class:`BenchmarkReference` from a reference, a mapping of its fields, or an id.

    ``currency`` and ``unit`` fill those fields when the value leaves them out;
    if the value states a different one, the call is refused. Units are put in
    canonical spelling and currencies in upper case.
    """
    if isinstance(value, BenchmarkReference):
        fields = {name: getattr(value, name) for name in _BENCHMARK_FIELDS}
    elif isinstance(value, Mapping):
        unknown = set(value) - _BENCHMARK_FIELDS
        if unknown:
            raise SwapValidationError(f"Unknown benchmark fields: {', '.join(sorted(map(str, unknown)))}")
        fields = dict(value)
    elif isinstance(value, str):
        fields = {"benchmark_id": value}
    else:
        raise SwapValidationError(f"Cannot read a benchmark from a {type(value).__name__}")
    benchmark_id = fields.get("benchmark_id")
    if not isinstance(benchmark_id, str) or not benchmark_id.strip():
        raise SwapValidationError("A benchmark has a non-empty id")
    fields["benchmark_id"] = benchmark_id.strip()
    for name, supplied, clean in (("currency", currency, lambda c: c.strip().upper()),
                                  ("unit", unit, normalise_unit)):
        stated = fields.get(name)
        stated = clean(stated) if isinstance(stated, str) and stated.strip() else None
        supplied = clean(supplied) if isinstance(supplied, str) and supplied.strip() else None
        if stated and supplied and stated != supplied:
            raise SwapValidationError(f"Benchmark {fields['benchmark_id']} states {name} {stated}, not {supplied}")
        fields[name] = stated or supplied
    if isinstance(value, BenchmarkReference):
        from dataclasses import replace
        return replace(value, **{k: fields[k] for k in ("benchmark_id", "currency", "unit")})
    return BenchmarkReference(**fields)

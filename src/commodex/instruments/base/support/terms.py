"""Typed terms from decoded JSON, converted by a record class's own field annotations.

Shared by every family's record adapters. Decimals and dates come from
strings, enums from their values, references from ids, nested records from
objects; a term the class does not declare is refused. A family passes its
error class and any extra conversions (for its own product types).
"""

from __future__ import annotations

import dataclasses
import types
import typing
from collections.abc import Callable, Mapping
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from functools import cache

from ..references import BenchmarkReference

__all__ = ["TermConverter", "convert_term", "record_from_terms"]


@cache
def _hints(cls) -> dict:
    return typing.get_type_hints(cls)


@dataclasses.dataclass(frozen=True, slots=True)
class TermConverter:
    """Converts decoded JSON to annotated types, raising ``error``; ``special`` maps a type to its own reader."""

    error: type[Exception] = ValueError
    special: Mapping[type, Callable[[object], object]] = dataclasses.field(default_factory=dict)

    def record(self, cls, value, *, exclude: frozenset[str] = frozenset(), given: Mapping | None = None):
        """An instance of dataclass ``cls`` from an object of its terms (``given`` are passed through as is)."""
        if not isinstance(value, Mapping):
            raise self.error(f"{cls.__name__} is given as an object")
        hints = _hints(cls)
        names = {f.name for f in dataclasses.fields(cls) if f.init} - set(exclude)
        unknown = sorted(set(value) - names)
        if unknown:
            raise self.error(f"{cls.__name__} has no terms {unknown}")
        return cls(**dict(given or {}), **{key: self.convert(hints[key], item) for key, item in value.items()})

    def convert(self, hint, value):
        """``value`` (decoded JSON) as an instance of the annotated type ``hint``."""
        error = self.error
        origin, args = typing.get_origin(hint), typing.get_args(hint)
        if origin in (typing.Union, types.UnionType):
            if value is None and type(None) in args:
                return None
            errors = []
            for member in (a for a in args if a is not type(None)):
                try:
                    return self.convert(member, value)
                except (error, ValueError, TypeError, KeyError) as exc:
                    errors.append(str(exc))
            raise error(f"{value!r} is none of {hint}: {'; '.join(errors)}")
        if origin in (tuple, frozenset, set, list):
            if not isinstance(value, list):
                raise error(f"Expected a list for {hint}")
            item = args[0] if args else typing.Any
            converted = [self.convert(item, v) for v in value]
            return frozenset(converted) if origin in (frozenset, set) else tuple(converted)
        if origin in (dict, Mapping) or hint is Mapping:
            if not isinstance(value, Mapping):
                raise error(f"Expected an object for {hint}")
            key_type, value_type = args or (str, typing.Any)
            return {self.convert(key_type, k): self.convert(value_type, v) for k, v in value.items()}
        if hint is typing.Any:
            return value
        supertype = getattr(hint, "__supertype__", None)  # a NewType identifier such as LegId
        if supertype is not None:
            return hint(self.convert(supertype, value))
        if hint in self.special:
            return self.special[hint](value)
        if hint is Decimal:
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise error(f"Exact values are strings or integers, not {value!r}")
            return Decimal(value)
        if hint in (int, bool, str):
            if type(value) is not hint:
                raise error(f"Expected {hint.__name__}, got {value!r}")
            return value
        if hint is date:
            return date.fromisoformat(value)
        if hint is time:
            return time.fromisoformat(value)
        if hint is datetime:
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise error(f"{value!r} needs a UTC offset")
            return parsed
        if isinstance(hint, type) and issubclass(hint, Enum):
            return hint(value)
        if isinstance(hint, type) and issubclass(hint, str):  # an identifier class such as InstrumentId
            if not isinstance(value, str):
                raise error(f"Expected text for {hint.__name__}, got {value!r}")
            return hint(value)
        if hint is BenchmarkReference and isinstance(value, str):
            return BenchmarkReference(benchmark_id=value)
        if isinstance(hint, type) and dataclasses.is_dataclass(hint):
            return self.record(hint, value)
        raise error(f"Terms of type {hint} are not in the version 1 record format")


def convert_term(hint, value, *, error: type[Exception] = ValueError):
    return TermConverter(error).convert(hint, value)


def record_from_terms(cls, value, *, error: type[Exception] = ValueError):
    return TermConverter(error).record(cls, value)

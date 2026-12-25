"""Sector terms from records: JSON values converted by the sector class's own field types.

A ``futures_contract`` record that names a sector is wrapped in that
sector's class, with ``sector_terms`` converted field by field from the
class's type annotations (Decimals and dates from strings, enums from their
values, references from ids, nested records from objects). The sector
class then applies its own rules, exactly as when it is built in code; a
term it does not declare is refused.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from functools import cache

from ...base.references import BenchmarkReference
from ..base import FuturesInstrument, FuturesProduct
from ..exceptions import FuturesValidationError
from ..registry import sector_class

__all__ = ["convert_term", "sector_contract"]


@cache
def _hints(cls) -> dict:
    return typing.get_type_hints(cls)


def _record(cls, value):
    if not isinstance(value, Mapping):
        raise FuturesValidationError(f"{cls.__name__} is given as an object")
    hints = _hints(cls)
    names = {f.name for f in dataclasses.fields(cls) if f.init}
    unknown = sorted(set(value) - names)
    if unknown:
        raise FuturesValidationError(f"{cls.__name__} has no terms {unknown}")
    return cls(**{key: convert_term(hints[key], item) for key, item in value.items()})


def convert_term(hint, value):
    """``value`` (decoded JSON) as an instance of the annotated type ``hint``."""
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin in (typing.Union, types.UnionType):
        if value is None and type(None) in args:
            return None
        errors = []
        for member in (a for a in args if a is not type(None)):
            try:
                return convert_term(member, value)
            except (FuturesValidationError, ValueError, TypeError, KeyError) as exc:
                errors.append(str(exc))
        raise FuturesValidationError(f"{value!r} is none of {hint}: {'; '.join(errors)}")
    if origin in (tuple, frozenset, set, list):
        if not isinstance(value, list):
            raise FuturesValidationError(f"Expected a list for {hint}")
        item = args[0] if args else typing.Any
        converted = [convert_term(item, v) for v in value]
        return frozenset(converted) if origin in (frozenset, set) else tuple(converted)
    if origin in (dict, Mapping) or hint is Mapping:
        if not isinstance(value, Mapping):
            raise FuturesValidationError(f"Expected an object for {hint}")
        key_type, value_type = args or (str, typing.Any)
        return {convert_term(key_type, k): convert_term(value_type, v) for k, v in value.items()}
    if hint is typing.Any:
        return value
    if hint is Decimal:
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise FuturesValidationError(f"Exact values are strings or integers, not {value!r}")
        return Decimal(value)
    if hint in (int, bool, str):
        if type(value) is not hint:
            raise FuturesValidationError(f"Expected {hint.__name__}, got {value!r}")
        return value
    if hint is date:
        return date.fromisoformat(value)
    if hint is datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            raise FuturesValidationError(f"{value!r} needs a UTC offset")
        return parsed
    if isinstance(hint, type) and issubclass(hint, Enum):
        return hint(value)
    if hint is BenchmarkReference and isinstance(value, str):
        return BenchmarkReference(benchmark_id=value)
    if hint is FuturesProduct:
        from .product_definitions import product

        return product(value)
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        return _record(hint, value)
    raise FuturesValidationError(f"Terms of type {hint} are not in the version 1 record format")


def sector_contract(name: str, contract: FuturesInstrument, terms: Mapping | None = None):
    """``contract`` wrapped in the sector class registered as ``name``, with its converted terms."""
    cls = sector_class(name)
    terms = dict(terms or {})
    if "contract" in terms:
        raise FuturesValidationError("sector_terms cannot replace the contract")
    hints = _hints(cls)
    names = {f.name for f in dataclasses.fields(cls) if f.init} - {"contract"}
    unknown = sorted(set(terms) - names)
    if unknown:
        raise FuturesValidationError(f"Sector {name!r} has no terms {unknown}")
    return cls(contract=contract, **{key: convert_term(hints[key], value) for key, value in terms.items()})

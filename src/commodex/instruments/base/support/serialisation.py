"""Lossless, safe, deterministic serialisation of instrument records, shared by every family.

Records are written in Core's bounded document format inside a versioned
envelope ``(schema, data, digest)``:

* **Lossless.** Decimals stay decimals, dates stay dates, enums keep their
  class, and ``from_json(to_json(x)) == x``. Mappings with non-text keys are
  kept as ordered pairs.
* **Safe.** Only frozen records and enums defined in the allowed Commodex
  packages can be rebuilt; a payload cannot name a module to import or a
  function to call.
* **Checked.** The envelope carries a SHA-256 digest of the data, so a
  tampered or truncated document is rejected rather than half-loaded.
* **Deterministic.** The same value always serialises to the same text.

A family makes one :class:`RecordSerialiser` with its allowed packages, its
:class:`~.migrations.SchemaMigrations` and its error class.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
from hashlib import sha256
from types import MappingProxyType

from ....core.calendar import serialisation as calendar
from ....core.units.registry import Quantity, quantity_from_dict, quantity_to_dict
from ....core.units.types import PhysicalQuantity
from .migrations import SchemaMigrations

__all__ = ["SHARED_PACKAGES", "RecordSerialiser"]

# Packages every family may read records from; a family adds its own.
SHARED_PACKAGES = (
    "commodex.instruments.base", "commodex.instruments.cashflows", "commodex.instruments.lifecycle",
    "commodex.instruments.observables", "commodex.instruments.payoffs", "commodex.instruments.specifications",
    "commodex.core.conventions", "commodex.core.units",
)
_SKIP = ("commodex.core.calendar.",)  # Core's encoder already owns calendar records


class _Records(Mapping):
    """Record classes a document may contain, resolved on demand and cached.

    A tag is ``module.QualifiedName``. It resolves only if the module lies in
    one of the allowed Commodex packages and the attribute is a frozen
    dataclass or an enum defined in that very module, so a payload can never
    reach code outside those packages. Nothing is scanned up front.
    """

    def __init__(self, packages: tuple[str, ...]):
        self._packages = tuple(name + "." for name in packages)
        self._found: dict[str, type | None] = {}

    def _resolve(self, tag: str) -> type | None:
        if tag in self._found:
            return self._found[tag]
        found = None
        parts = tag.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            module_name, qualname = ".".join(parts[:cut]), parts[cut:]
            if not module_name.startswith(self._packages) or module_name.startswith(_SKIP) or ".tests" in module_name:
                continue
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
            value = module
            for name in qualname:
                value = getattr(value, name, None)
            if (isinstance(value, type) and value.__module__ == module_name
                    and value.__qualname__ == ".".join(qualname)
                    and (issubclass(value, Enum) or (is_dataclass(value) and value.__dataclass_params__.frozen))):
                found = value
            break
        self._found[tag] = found
        return found

    def __contains__(self, tag) -> bool:
        return isinstance(tag, str) and self._resolve(tag) is not None

    def __getitem__(self, tag: str) -> type:
        cls = self._resolve(tag)
        if cls is None:
            raise KeyError(tag)
        return cls

    def __iter__(self):
        return iter(sorted(k for k, v in self._found.items() if v is not None))

    def __len__(self) -> int:
        return sum(v is not None for v in self._found.values())


def _tag(cls) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _pack(value, records):
    from ...cashflows import serialisation as flows
    from ...cashflows.base import CashFlow

    if isinstance(value, CashFlow):
        return ("cashflow", flows.cashflow_to_json(value))
    if isinstance(value, Quantity):
        return ("measurement", quantity_to_dict(value))
    if isinstance(value, PhysicalQuantity):
        return ("quantity", quantity_to_dict(value.quantity), value.location, value.commodity_id)
    if isinstance(value, type):
        if _tag(value) not in records:
            raise TypeError(f"Cannot serialise the class {value.__qualname__}")
        return ("class", _tag(value))
    tag = _tag(type(value))
    if tag in records:
        if isinstance(value, Enum):
            return ("enum", tag, value.value)
        return ("record", tag, {f.name: _pack(getattr(value, f.name), records) for f in fields(value) if f.init})
    if isinstance(value, Enum):
        return value  # a Core calendar enum: its encoder owns it
    if isinstance(value, str):
        return str(value)
    if isinstance(value, Mapping):
        if all(type(k) is str for k in value):
            return {k: _pack(v, records) for k, v in value.items()}
        return ("pairs", tuple((_pack(k, records), _pack(v, records)) for k, v in value.items()))
    if isinstance(value, (tuple, list)):
        return ("sequence", tuple(_pack(v, records) for v in value))
    if isinstance(value, frozenset):
        return ("set", frozenset(_pack(v, records) for v in value))
    if callable(value) and not is_dataclass(value):
        raise TypeError(f"Cannot serialise the callable {getattr(value, '__qualname__', value)!r}")
    return value


def _unpack(value, records):
    from ...cashflows import serialisation as flows

    def again(item):
        return _unpack(item, records)

    if isinstance(value, Mapping):
        return MappingProxyType({k: again(v) for k, v in value.items()})
    if not isinstance(value, tuple):
        return value
    match value:
        case ("cashflow", data):
            return flows.cashflow_from_json(data)
        case ("measurement", data):
            return quantity_from_dict(dict(data))
        case ("quantity", data, location, commodity):
            return PhysicalQuantity(quantity_from_dict(dict(data)), location=location, commodity_id=commodity)
        case ("sequence", items):
            return tuple(map(again, items))
        case ("set", items):
            return frozenset(map(again, items))
        case ("pairs", items):
            return MappingProxyType({again(k): again(v) for k, v in items})
        case ("class", tag) if tag in records:
            return records[tag]
        case ("enum", tag, raw) if tag in records and issubclass(records[tag], Enum):
            return records[tag](raw)
        case ("record", tag, data) if tag in records and is_dataclass(records[tag]):
            cls = records[tag]
            expected = {f.name for f in fields(cls) if f.init}
            if not set(data) <= expected:
                raise ValueError(f"Unexpected fields for {tag}: {sorted(set(data) - expected)}")
            return cls(**{k: again(v) for k, v in data.items()})
    raise ValueError("Unknown record in document")


def _digest(data) -> str:
    return sha256(calendar.dumps(data).encode("utf-8")).hexdigest()


class RecordSerialiser:
    """One family's serialiser."""

    def __init__(self, *, family: str, packages: Iterable[str], schema: SchemaMigrations,
                 error: type[Exception]):
        self.family, self.schema, self.error = family, schema, error
        self.packages = tuple(dict.fromkeys((*packages, *SHARED_PACKAGES)))
        self._records = _Records(self.packages)

    def records(self) -> Mapping[str, type]:
        """The record classes resolved so far; any allowed record resolves on first use."""
        return self._records

    def _boundary(self, name, fn, *args):
        try:
            return fn(*args)
        except self.error:
            raise
        except Exception as exc:
            raise self.error(f"{name} failed ({exc})") from exc

    def _document(self, value):
        if not (is_dataclass(value) and _tag(type(value)) in self._records):
            raise TypeError(f"Cannot serialise a {type(value).__name__} as a {self.family} document")
        data = _pack(value, self._records)
        return self.schema.current, data, _digest(data)

    def _restore(self, document):
        document = self.schema.migrate(document)
        _, data, digest = document
        if _digest(data) != digest:
            raise ValueError("The document does not match its fingerprint")
        return _unpack(data, self._records)

    def to_dict(self, value):
        return self._boundary("to_dict", lambda: calendar.to_dict(self._document(value)))

    def from_dict(self, payload):
        return self._boundary("from_dict", lambda: self._restore(calendar.from_dict(payload)))

    def to_json(self, value) -> str:
        return self._boundary("to_json", lambda: calendar.dumps(self._document(value)))

    def from_json(self, text: str):
        return self._boundary("from_json", lambda: self._restore(calendar.loads(text)))

    def migrate_payload(self, payload):
        """Read a payload of any supported schema and write it at the current schema."""
        return self._boundary("migrate_payload", lambda: self.to_dict(self.from_dict(payload)))

    def dumps_value(self, value) -> str:
        """Canonical text of a value without the envelope (used for fingerprints)."""
        return self._boundary("dumps_value", lambda: calendar.dumps(_pack(value, self._records)))

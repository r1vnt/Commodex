"""Settlement-scoped serialisation over the package's lossless convention codec.

Every type exported from :mod:`commodex.core.conventions.settlement` is already
allow-listed by :mod:`commodex.core.conventions.serialisation`, which handles
Decimals, dates, enums, frozen mappings and schema versioning. This module
adds the settlement-specific parts:

* Type-checked loading. :func:`from_dict` and :func:`from_json` reject a
  payload that decodes to something other than a settlement record, and can
  require one exact type with ``expected``.
* Obligation ledgers as JSON Lines, one obligation per line, for audit export.
* Content fingerprints for results and obligations.

The package codec is imported lazily, so importing this package never pulls in
the full serialisation stack.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypeVar

from ..exceptions import ConventionSerialisationError
from .types import SettlementObligation, SettlementResult

__all__ = [
    "SettlementSerialisationError",
    "fingerprint",
    "from_dict",
    "from_json",
    "obligations_from_jsonl",
    "obligations_to_jsonl",
    "to_dict",
    "to_json",
]

_PACKAGE = __name__.rsplit(".", 1)[0]  # commodex.core.conventions.settlement
T = TypeVar("T")


class SettlementSerialisationError(ConventionSerialisationError):
    """Raised for non-settlement values or payloads of an unexpected type."""

    default_code = "CONV_SET_SER_001"


def _codec():
    from .. import serialisation  # lazy: avoids importing the codec with this package

    return serialisation


def _is_settlement(value: object) -> bool:
    module = type(value).__module__
    return module == _PACKAGE or module.startswith(_PACKAGE + ".")


def _require_settlement(value: object) -> None:
    if not _is_settlement(value):
        raise SettlementSerialisationError(
            f"{type(value).__name__} is not a settlement record; use "
            "commodex.core.conventions.serialisation for other conventions"
        )


def _check_loaded(value: Any, expected: type[T] | tuple[type, ...] | None) -> Any:
    if not _is_settlement(value):
        raise SettlementSerialisationError(
            f"Payload decoded to {type(value).__name__}, not a settlement record"
        )
    if expected is not None and not isinstance(value, expected):
        names = expected.__name__ if isinstance(expected, type) else "/".join(t.__name__ for t in expected)
        raise SettlementSerialisationError(f"Expected {names}, got {type(value).__name__}")
    return value


def to_dict(value: Any, **options: Any) -> dict[str, Any]:
    """Encode one settlement record. Options pass to the package codec."""
    _require_settlement(value)
    return _codec().to_dict(value, **options)


def from_dict(data: Any, *, expected: type[T] | tuple[type, ...] | None = None, **options: Any) -> Any:
    """Decode a settlement record, optionally requiring an ``expected`` type."""
    try:
        value = _codec().from_dict(data, **options)
    except ConventionSerialisationError:
        raise
    except (TypeError, ValueError, KeyError) as exc:
        raise SettlementSerialisationError(f"Invalid settlement payload: {exc}", cause=exc) from exc
    return _check_loaded(value, expected)


def to_json(value: Any, *, indent: int | None = 2, **options: Any) -> str:
    _require_settlement(value)
    return _codec().to_json(value, indent=indent, **options)


def from_json(text: str, *, expected: type[T] | tuple[type, ...] | None = None, **options: Any) -> Any:
    try:
        value = _codec().from_json(text, **options)
    except ConventionSerialisationError:
        raise
    except (TypeError, ValueError, KeyError) as exc:
        raise SettlementSerialisationError(f"Invalid settlement JSON: {exc}", cause=exc) from exc
    return _check_loaded(value, expected)


def obligations_to_jsonl(obligations: Iterable[SettlementObligation]) -> str:
    """One canonical JSON object per line, in input order. Accepts a result's obligations."""
    items = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in items):
        raise TypeError("Expected SettlementObligation instances")
    return _codec().to_json_lines(items)


def obligations_from_jsonl(text: str, **options: Any) -> tuple[SettlementObligation, ...]:
    """Inverse of :func:`obligations_to_jsonl`. Every line must hold an obligation."""
    items = _codec().from_json_lines(text, **options)
    for item in items:
        _check_loaded(item, SettlementObligation)
    return tuple(items)


def fingerprint(value: SettlementResult | SettlementObligation | Any) -> str:
    """``sha256:<hex>`` over the canonical encoding. Equal records give equal fingerprints."""
    _require_settlement(value)
    return _codec().fingerprint(value)

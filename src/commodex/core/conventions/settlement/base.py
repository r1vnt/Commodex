"""Shared building blocks for settlement modules: input coercion and direction rules.

The coercion helpers are the canonical versions of the private ``_text``,
``_decimal`` and similar functions repeated across this package. They keep the
same semantics as :mod:`.types`: exact ``date`` (not ``datetime``), exact
``bool``, integers that are not booleans, and finite Decimals that reject
floats. New settlement modules should import them from here.

The direction rule turns a signed amount into payer, receiver and magnitude.
Obligations always carry a non-negative amount, and the sign is expressed by
which party pays.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import NamedTuple, cast

from ...calendar.provenance import freeze_audit_value
from .enums import SettlementEvent

__all__ = [
    "Direction",
    "default_obligation_id",
    "exact_bool",
    "exact_date",
    "exact_int",
    "finite_decimal",
    "freeze_mapping",
    "optional_date",
    "optional_text",
    "require_text",
    "resolve_direction",
]


# ---------------------------------------------------------------------------
# Coercion
# ---------------------------------------------------------------------------


def require_text(value: object, name: str) -> str:
    """Return ``value`` stripped. Reject non-strings and blank strings."""
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def optional_text(value: object, name: str) -> str | None:
    return None if value is None else require_text(value, name)


def exact_date(value: object, name: str) -> date:
    """Require a civil ``date``. A ``datetime`` is rejected, not truncated."""
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def optional_date(value: object, name: str) -> date | None:
    return None if value is None else exact_date(value, name)


def exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def finite_decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    """Accept Decimal or int (never float or bool) and require a finite result."""
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def freeze_mapping(data: Mapping[str, object]) -> Mapping[str, object]:
    """Return a deeply frozen, read-only copy suitable for audit records."""
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


# ---------------------------------------------------------------------------
# Direction and identity
# ---------------------------------------------------------------------------


class Direction(NamedTuple):
    """Who pays (or delivers) whom, and the non-negative magnitude."""

    payer_id: str
    receiver_id: str
    magnitude: Decimal


def resolve_direction(
    signed_value: Decimal | int,
    *,
    positive_payer: str,
    positive_receiver: str,
) -> Direction:
    """Orient a signed amount or quantity.

    A positive value flows from ``positive_payer`` to ``positive_receiver``. A
    negative value reverses the parties, and the magnitude is always
    non-negative. For a long cash-settled position, ``positive_payer`` is the
    counterparty and ``positive_receiver`` the holder, so a gain is paid to
    the holder.
    """
    value = finite_decimal(signed_value, "signed_value")
    payer = require_text(positive_payer, "positive_payer")
    receiver = require_text(positive_receiver, "positive_receiver")
    if payer == receiver:
        raise ValueError("positive_payer and positive_receiver must differ")
    if value >= 0:
        return Direction(payer, receiver, value)
    return Direction(receiver, payer, -value)


def default_obligation_id(
    contract_id: str,
    event: SettlementEvent | str,
    due_date: date,
    kind: str,
) -> str:
    """Deterministic id in the form used by the evaluators.

    Example: ``"C1:final_settlement:2026-01-05:cash"``.
    """
    return ":".join((
        require_text(contract_id, "contract_id"),
        SettlementEvent(event).value,
        exact_date(due_date, "due_date").isoformat(),
        require_text(kind, "kind"),
    ))

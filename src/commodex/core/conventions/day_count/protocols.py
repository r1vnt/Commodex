"""Structural extension points for custom day-count calculators and registries.

Runtime checks verify member presence only. Type checkers verify signatures.
:class:`~.types.DayCountConvention` and :class:`~.registry.DayCountRegistry`
satisfy these protocols, but any object with the same shape can be used.

Calculators take ``(start, end)`` positionally and contract inputs (a
denominator, coupon frequency or calendar) as keywords. Business-day
calculators expect a Calendar object satisfying :class:`BusinessCalendarProtocol`
or the joint and composite calendars that Calendar accepts.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from ...calendar.protocols import BusinessCalendarProtocol

__all__ = [
    "BusinessCalendarProtocol",
    "DayCountCalculator",
    "DayCountDefinition",
    "DayCountRegistryProtocol",
    "DayCountResolver",
    "YearFractionCalculator",
]


@runtime_checkable
class YearFractionCalculator(Protocol):
    """Return a signed Decimal year fraction. Reversing the dates reverses the sign."""

    def __call__(self, start: date, end: date, /, **options: Any) -> Decimal: ...


@runtime_checkable
class DayCountCalculator(Protocol):
    """Return the signed convention numerator, e.g. actual or 30/360 days."""

    def __call__(self, start: date, end: date, /, **options: Any) -> int: ...


@runtime_checkable
class DayCountDefinition(Protocol):
    """A named pair of calculators, as stored in a day-count registry."""

    @property
    def convention_id(self) -> str: ...

    @property
    def year_fraction(self) -> YearFractionCalculator: ...

    @property
    def day_count(self) -> DayCountCalculator: ...


@runtime_checkable
class DayCountResolver(Protocol):
    """Look up a definition by case-insensitive name or alias.

    Raise ``ValueError`` for an unknown name.
    """

    def get(self, convention_id: str) -> DayCountDefinition: ...


@runtime_checkable
class DayCountRegistryProtocol(DayCountResolver, Protocol):
    """A resolver that also accepts registrations and enumerates its catalogue."""

    def register(self, convention: Any, *, aliases: Iterable[str] = ()) -> None: ...

    def list_conventions(self) -> tuple[DayCountDefinition, ...]: ...

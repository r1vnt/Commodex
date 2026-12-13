"""Structural extension points for convention catalogues and family operations.

Runtime checks verify member presence. Type checkers verify method signatures.
Implementations only need to support the capabilities they offer.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ..calendar.types import DeliveryPeriod, PricingPeriod
from .enums import ConventionFamily
from .types import ConventionContext, ConventionSpec

__all__ = [
    "BenchmarkConventionProtocol",
    "ConventionProvider",
    "ConventionProviderProtocol",
    "ConventionValidatorProtocol",
    "DayCountConventionProtocol",
    "DeliveryConventionProtocol",
    "PaymentConventionProtocol",
    "PricingConventionProtocol",
    "QualityConventionProtocol",
    "QuantityConventionProtocol",
    "SettlementConventionProtocol",
]


@runtime_checkable
class ConventionProvider(Protocol):
    """Provide individual contextual lookups and an enumerable catalogue."""

    @property
    def provider_id(self) -> str: ...

    def get_convention(
        self,
        convention_id: str,
        *,
        context: ConventionContext | None = None,
    ) -> ConventionSpec: ...

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]: ...


ConventionProviderProtocol = ConventionProvider


@runtime_checkable
class ConventionValidatorProtocol(Protocol):
    """Raise ValueError for an invalid definition or incompatible context."""

    def validate(
        self, spec: ConventionSpec, *, context: ConventionContext | None = None
    ) -> None: ...


@runtime_checkable
class DayCountConventionProtocol(Protocol):
    def year_fraction(
        self, start: date, end: date, *, context: ConventionContext | None = None
    ) -> Decimal: ...


@runtime_checkable
class SettlementConventionProtocol(Protocol):
    def settlement_date(
        self, trade_date: date, *, context: ConventionContext | None = None
    ) -> date: ...


@runtime_checkable
class PricingConventionProtocol(Protocol):
    def pricing_period(
        self, anchor: date, *, context: ConventionContext | None = None
    ) -> PricingPeriod: ...


@runtime_checkable
class DeliveryConventionProtocol(Protocol):
    def delivery_period(
        self, anchor: date, *, context: ConventionContext | None = None
    ) -> DeliveryPeriod: ...


@runtime_checkable
class QuantityConventionProtocol(Protocol):
    def normalize_quantity(
        self, quantity: Decimal, unit: str, *, context: ConventionContext | None = None
    ) -> Decimal:
        """Express the input in the convention's canonical unit."""
        ...


@runtime_checkable
class QualityConventionProtocol(Protocol):
    def validate_quality(
        self, measurements: Mapping[str, Decimal], *, context: ConventionContext | None = None
    ) -> None:
        """Raise ValueError when measurements fail the quality requirements."""
        ...


@runtime_checkable
class PaymentConventionProtocol(Protocol):
    def payment_date(
        self, anchor: date, *, context: ConventionContext | None = None
    ) -> date: ...


@runtime_checkable
class BenchmarkConventionProtocol(Protocol):
    def fixing_date(
        self, observation_date: date, *, context: ConventionContext | None = None
    ) -> date: ...

"""Resolved periods, quantities and flexibility of one forward (or one leg)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..references import GradeReference, LocationReference
from .diagnostics import ComponentStatus, Requirement


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPeriodResult:
    """Contractual dates as determined from the terms; open dates stay ``None``."""

    status: ComponentStatus
    trade_date: date | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    pricing_start: date | None = None
    pricing_end: date | None = None
    fixing_dates: tuple[date, ...] = ()
    final_price_determination: date | None = None
    payment_dates: tuple[date, ...] = ()
    maturity_date: date | None = None
    requirements: tuple[Requirement, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardFlexibilityResult:
    """Elections the contract grants, which were supplied, and which are still open."""

    status: ComponentStatus
    granted: tuple[str, ...] = ()
    elected: dict[str, object] = field(default_factory=dict)
    outstanding: tuple[str, ...] = ()
    requirements: tuple[Requirement, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardQuantityResult:
    """Unsigned contractual quantities in the contract unit.

    ``minimum`` and ``maximum`` are known from the terms even before an
    election; ``payable`` is the quantity pricing uses once it is determined.
    ``delivered`` is a supplied measurement, never a substitute for the
    contracted quantity.
    """

    status: ComponentStatus
    unit: str
    contracted: Decimal | None = None
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    elected: Decimal | None = None
    payable: Decimal | None = None
    delivered: Decimal | None = None
    requirements: tuple[Requirement, ...] = ()

    @property
    def outstanding_delivery(self) -> Decimal | None:
        if self.payable is None:
            return None
        return max(self.payable - (self.delivered or Decimal(0)), Decimal(0))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardElectionsView:
    """The location and grade that apply after elections (or the contract defaults)."""

    location: LocationReference | None = None
    grade: GradeReference | None = None


__all__ = ["ForwardElectionsView", "ForwardFlexibilityResult", "ForwardPeriodResult", "ForwardQuantityResult"]

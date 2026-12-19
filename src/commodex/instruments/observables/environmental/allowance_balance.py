"""Compliance allowance registry balance observations and reconciliation (Section 25.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "AllowanceBalanceObservation",
    "AllowanceBalanceReconciliation",
    "create_allowance_balance",
    "reconcile_allowance_balance",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowanceBalanceObservation:
    """Immutable externally supplied registry allowance account balance snapshot."""

    balance_id: str
    account_reference: str
    scheme_reference: str
    registry_reference: str
    quantity: Decimal
    unit: str = "allowance"
    allowance_type: str | None = None
    compliance_period: str | None = None
    vintage_year: int | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "balance_id", _text(self.balance_id, "balance_id"))
        object.__setattr__(self, "account_reference", _text(self.account_reference, "account_reference"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "allowance_type", _opt_text(self.allowance_type, "allowance_type"))
        object.__setattr__(self, "compliance_period", _opt_text(self.compliance_period, "compliance_period"))
        if self.vintage_year is not None:
            if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
                raise ValueError("vintage_year must be a valid calendar year integer")
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowanceBalanceReconciliation:
    """Explicit allowance account reconciliation reporting expected vs observed closing balance."""

    account_reference: str
    scheme_reference: str
    opening_balance: Decimal
    expected_closing_balance: Decimal
    observed_closing_balance: Decimal
    variance: Decimal
    is_reconciled: bool
    unit: str


def create_allowance_balance(
    balance_id: str,
    *,
    account_reference: str,
    scheme_reference: str,
    registry_reference: str,
    quantity: Decimal | int | str,
    **kwargs: Any,
) -> AllowanceBalanceObservation:
    """Create an immutable :class:`AllowanceBalanceObservation`."""
    return AllowanceBalanceObservation(
        balance_id=balance_id,
        account_reference=account_reference,
        scheme_reference=scheme_reference,
        registry_reference=registry_reference,
        quantity=quantity,  # type: ignore[arg-type]
        **kwargs,
    )


def reconcile_allowance_balance(
    opening: AllowanceBalanceObservation,
    closing: AllowanceBalanceObservation,
    *,
    allocated: Decimal | int | str = _ZERO,
    acquired: Decimal | int | str = _ZERO,
    transferred_out: Decimal | int | str = _ZERO,
    surrendered: Decimal | int | str = _ZERO,
) -> AllowanceBalanceReconciliation:
    """Reconcile opening + allocated + acquired - transferred_out - surrendered vs observed closing."""
    if not isinstance(opening, AllowanceBalanceObservation) or not isinstance(closing, AllowanceBalanceObservation):
        raise TypeError("opening and closing must be AllowanceBalanceObservation instances")
    if opening.account_reference != closing.account_reference:
        raise ValueError("opening and closing must reference the same account_reference")
    if opening.scheme_reference != closing.scheme_reference:
        raise ValueError("opening and closing must reference the same scheme_reference")

    alloc = _non_negative_decimal(allocated, "allocated")
    acq = _non_negative_decimal(acquired, "acquired")
    out = _non_negative_decimal(transferred_out, "transferred_out")
    surr = _non_negative_decimal(surrendered, "surrendered")

    expected = opening.quantity + alloc + acq - out - surr
    variance = closing.quantity - expected
    return AllowanceBalanceReconciliation(
        account_reference=opening.account_reference,
        scheme_reference=opening.scheme_reference,
        opening_balance=opening.quantity,
        expected_closing_balance=expected,
        observed_closing_balance=closing.quantity,
        variance=variance,
        is_reconciled=(variance == _ZERO),
        unit=opening.unit,
    )

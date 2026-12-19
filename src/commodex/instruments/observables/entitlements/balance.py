"""Observed registry entitlement account balances and reconciliation (Section 26)."""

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
    EntitlementKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "EntitlementBalanceObservation",
    "EntitlementBalanceReconciliation",
    "create_entitlement_balance",
    "reconcile_entitlement_balance",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementBalanceObservation:
    """Immutable externally supplied registry account balance snapshot (total, available, encumbered)."""

    balance_id: str
    account_reference: str
    registry_reference: str
    entitlement_kind: EntitlementKind | str
    total_quantity: Decimal
    unit: str
    available_quantity: Decimal | None = None
    encumbered_quantity: Decimal | None = None
    scheme_reference: str | None = None
    entitlement_reference: str | None = None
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
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        total = _non_negative_decimal(self.total_quantity, "total_quantity")
        object.__setattr__(self, "total_quantity", total)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        avail = _non_negative_decimal(self.available_quantity, "available_quantity") if self.available_quantity is not None else None
        enc = _non_negative_decimal(self.encumbered_quantity, "encumbered_quantity") if self.encumbered_quantity is not None else None
        if avail is not None and avail > total:
            raise ValueError(f"available_quantity ({avail}) cannot exceed total_quantity ({total})")
        if enc is not None and enc > total:
            raise ValueError(f"encumbered_quantity ({enc}) cannot exceed total_quantity ({total})")
        object.__setattr__(self, "available_quantity", avail)
        object.__setattr__(self, "encumbered_quantity", enc)
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "entitlement_reference", _opt_text(self.entitlement_reference, "entitlement_reference"))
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
class EntitlementBalanceReconciliation:
    """Reconciliation comparing opening + movements against observed closing balance without overwriting."""

    account_reference: str
    registry_reference: str
    opening_quantity: Decimal
    expected_closing_quantity: Decimal
    observed_closing_quantity: Decimal
    variance: Decimal
    is_reconciled: bool
    unit: str


def create_entitlement_balance(
    balance_id: str,
    *,
    account_reference: str,
    registry_reference: str,
    entitlement_kind: EntitlementKind | str,
    total_quantity: Decimal | int | str,
    unit: str,
    **kwargs: Any,
) -> EntitlementBalanceObservation:
    """Create an immutable :class:`EntitlementBalanceObservation`."""
    return EntitlementBalanceObservation(
        balance_id=balance_id,
        account_reference=account_reference,
        registry_reference=registry_reference,
        entitlement_kind=entitlement_kind,
        total_quantity=total_quantity,  # type: ignore[arg-type]
        unit=unit,
        **kwargs,
    )


def reconcile_entitlement_balance(
    opening: EntitlementBalanceObservation,
    closing: EntitlementBalanceObservation,
    *,
    issued: Decimal | int | str = _ZERO,
    transferred_in: Decimal | int | str = _ZERO,
    transferred_out: Decimal | int | str = _ZERO,
    redeemed: Decimal | int | str = _ZERO,
    retired: Decimal | int | str = _ZERO,
    surrendered: Decimal | int | str = _ZERO,
    cancelled: Decimal | int | str = _ZERO,
) -> EntitlementBalanceReconciliation:
    """Compute expected closing balance from opening plus observed registry movements vs observed closing."""
    if not isinstance(opening, EntitlementBalanceObservation) or not isinstance(closing, EntitlementBalanceObservation):
        raise TypeError("opening and closing must be EntitlementBalanceObservation instances")
    if opening.account_reference != closing.account_reference or opening.registry_reference != closing.registry_reference:
        raise ValueError("opening and closing must share account_reference and registry_reference")
    if opening.unit.strip().lower() != closing.unit.strip().lower():
        raise ValueError(f"Unit mismatch: {opening.unit!r} vs {closing.unit!r}")

    expected = (
        opening.total_quantity
        + _non_negative_decimal(issued, "issued")
        + _non_negative_decimal(transferred_in, "transferred_in")
        - _non_negative_decimal(transferred_out, "transferred_out")
        - _non_negative_decimal(redeemed, "redeemed")
        - _non_negative_decimal(retired, "retired")
        - _non_negative_decimal(surrendered, "surrendered")
        - _non_negative_decimal(cancelled, "cancelled")
    )
    variance = closing.total_quantity - expected
    return EntitlementBalanceReconciliation(
        account_reference=opening.account_reference,
        registry_reference=opening.registry_reference,
        opening_quantity=opening.total_quantity,
        expected_closing_quantity=expected,
        observed_closing_quantity=closing.total_quantity,
        variance=variance,
        is_reconciled=(variance == _ZERO),
        unit=opening.unit,
    )

"""Externally supplied transport, freight, demurrage, and port cost observations (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    TransportCostCategory,
    _exact_decimal,
    _freeze_meta,
    _normalize_currency,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "TransportCostObservation",
    "create_transport_cost_observation",
    "aggregate_transport_costs",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportCostObservation:
    """Immutable externally supplied transport or logistics commercial cost observation."""

    cost_id: str
    shipment_id: str
    category: TransportCostCategory | str
    amount: Decimal
    currency: str
    unit_basis: str | None = None
    is_lump_sum: bool = True
    cost_date: date | None = None
    invoice_reference: str | None = None
    counterparty_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "cost_id", _text(self.cost_id, "cost_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        cat = (
            self.category
            if isinstance(self.category, TransportCostCategory)
            else TransportCostCategory(str(self.category))
        )
        object.__setattr__(self, "category", cat)
        amt = _exact_decimal(self.amount, "amount")
        # Despatch or credit adjustments may be negative; standard charges should be non-negative unless explicitly despatch
        if amt < _ZERO and cat is not TransportCostCategory.DESPATCH:
            raise ValueError(f"amount cannot be negative for cost category {cat.value!r} (got {amt})")
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "unit_basis", _opt_text(self.unit_basis, "unit_basis"))
        if not isinstance(self.is_lump_sum, bool):
            raise TypeError("is_lump_sum must be a bool")
        object.__setattr__(self, "cost_date", _opt_date(self.cost_date, "cost_date"))
        object.__setattr__(self, "invoice_reference", _opt_text(self.invoice_reference, "invoice_reference"))
        object.__setattr__(self, "counterparty_reference", _opt_text(self.counterparty_reference, "counterparty_reference"))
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


def create_transport_cost_observation(
    cost_id: str,
    *,
    shipment_id: str,
    category: TransportCostCategory | str,
    amount: Decimal | int | str,
    currency: str,
    **kwargs: Any,
) -> TransportCostObservation:
    """Create an immutable :class:`TransportCostObservation`."""
    return TransportCostObservation(
        cost_id=cost_id,
        shipment_id=shipment_id,
        category=category,
        amount=amount,  # type: ignore[arg-type]
        currency=currency,
        **kwargs,
    )


def aggregate_transport_costs(
    costs: Sequence[TransportCostObservation],
    *,
    currency: str | None = None,
) -> Decimal:
    """Sum lump-sum transport cost observations in a single currency without silent FX mixing."""
    if not costs:
        return _ZERO
    target_ccy = _normalize_currency(currency, "currency") if currency is not None else costs[0].currency
    total = _ZERO
    for item in costs:
        if not isinstance(item, TransportCostObservation):
            raise TypeError("All elements must be TransportCostObservation instances")
        if not item.is_lump_sum:
            raise ValueError(
                f"Cannot sum per-unit rate cost {item.cost_id!r} ({item.unit_basis}) with lump-sum totals"
            )
        if item.currency != target_ccy:
            raise ValueError(
                f"Currency mismatch on {item.cost_id!r}: expected {target_ccy!r}, got {item.currency!r}"
            )
        total += item.amount
    return total

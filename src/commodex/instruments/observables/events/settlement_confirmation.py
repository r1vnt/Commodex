"""External cash, physical, or hybrid settlement confirmation observations (Section 27.1)."""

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
    ConfirmationOutcome,
    _exact_decimal,
    _freeze_meta,
    _non_negative_decimal,
    _normalize_currency,
    _opt_date,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "SettlementConfirmationObservation",
    "record_settlement_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementConfirmationObservation:
    """Immutable externally supplied settlement confirmation record."""

    confirmation_id: str
    settlement_reference: str
    settlement_method: str
    confirmed_at: datetime
    outcome: ConfirmationOutcome | str = ConfirmationOutcome.CONFIRMED
    settlement_date: date | None = None
    cash_amount: Decimal | None = None
    currency: str | None = None
    physical_quantity: Decimal | None = None
    physical_unit: str | None = None
    clearing_house_or_counterparty: str | None = None
    contract_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "settlement_reference", _text(self.settlement_reference, "settlement_reference"))
        object.__setattr__(self, "settlement_method", _text(self.settlement_method, "settlement_method"))
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        object.__setattr__(self, "settlement_date", _opt_date(self.settlement_date, "settlement_date"))
        if self.cash_amount is not None:
            object.__setattr__(self, "cash_amount", _exact_decimal(self.cash_amount, "cash_amount"))
            object.__setattr__(self, "currency", _normalize_currency(self.currency or "", "currency"))
        else:
            object.__setattr__(
                self,
                "currency",
                _normalize_currency(self.currency, "currency") if self.currency is not None else None,
            )
        if self.physical_quantity is not None:
            object.__setattr__(self, "physical_quantity", _non_negative_decimal(self.physical_quantity, "physical_quantity"))
            object.__setattr__(self, "physical_unit", _text(self.physical_unit or "", "physical_unit"))
        else:
            object.__setattr__(self, "physical_unit", _opt_text(self.physical_unit, "physical_unit"))
        object.__setattr__(
            self,
            "clearing_house_or_counterparty",
            _opt_text(self.clearing_house_or_counterparty, "clearing_house_or_counterparty"),
        )
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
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


def record_settlement_confirmation(
    confirmation_id: str,
    *,
    settlement_reference: str,
    settlement_method: str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> SettlementConfirmationObservation:
    """Create an immutable :class:`SettlementConfirmationObservation`."""
    return SettlementConfirmationObservation(
        confirmation_id=confirmation_id,
        settlement_reference=settlement_reference,
        settlement_method=settlement_method,
        confirmed_at=confirmed_at,
        **kwargs,
    )

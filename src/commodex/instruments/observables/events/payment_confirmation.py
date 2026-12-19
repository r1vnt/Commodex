"""External payment received/sent confirmation observations (Section 27.1).

Confirmation that a payment was received is an observation. Marking the corresponding
monetary obligation discharged is a separate Lifecycle operation.
"""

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
    _freeze_meta,
    _normalize_currency,
    _opt_date,
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "PaymentConfirmationObservation",
    "record_payment_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentConfirmationObservation:
    """Immutable externally supplied payment receipt/settlement confirmation."""

    confirmation_id: str
    payment_reference: str
    amount: Decimal
    currency: str
    confirmed_at: datetime
    outcome: ConfirmationOutcome | str = ConfirmationOutcome.CONFIRMED
    value_date: date | None = None
    payer_reference: str | None = None
    payee_reference: str | None = None
    settlement_rail_reference: str | None = None
    invoice_reference: str | None = None
    contract_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "payment_reference", _text(self.payment_reference, "payment_reference"))
        object.__setattr__(self, "amount", _positive_decimal(self.amount, "amount"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        object.__setattr__(self, "value_date", _opt_date(self.value_date, "value_date"))
        object.__setattr__(self, "payer_reference", _opt_text(self.payer_reference, "payer_reference"))
        object.__setattr__(self, "payee_reference", _opt_text(self.payee_reference, "payee_reference"))
        object.__setattr__(self, "settlement_rail_reference", _opt_text(self.settlement_rail_reference, "settlement_rail_reference"))
        object.__setattr__(self, "invoice_reference", _opt_text(self.invoice_reference, "invoice_reference"))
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


def record_payment_confirmation(
    confirmation_id: str,
    *,
    payment_reference: str,
    amount: Decimal | int | str,
    currency: str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> PaymentConfirmationObservation:
    """Create an immutable :class:`PaymentConfirmationObservation`."""
    return PaymentConfirmationObservation(
        confirmation_id=confirmation_id,
        payment_reference=payment_reference,
        amount=amount,  # type: ignore[arg-type]
        currency=currency,
        confirmed_at=confirmed_at,
        **kwargs,
    )

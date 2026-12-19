"""Gas and power system operator balancing action observations (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    BalancingDirection,
    _exact_decimal,
    _freeze_meta,
    _non_negative_decimal,
    _normalize_currency,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "BalancingActionObservation",
    "create_balancing_action",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BalancingActionObservation:
    """Immutable externally supplied gas or power grid balancing action observation."""

    balancing_id: str
    balancing_zone: str
    commodity: str
    direction: BalancingDirection | str
    quantity: Decimal
    unit: str
    interval: ObservationWindow
    facility_id: str | None = None
    system_operator_reference: str | None = None
    action_type: str | None = None
    balancing_price: Decimal | None = None
    currency: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "balancing_id", _text(self.balancing_id, "balancing_id"))
        object.__setattr__(self, "balancing_zone", _text(self.balancing_zone, "balancing_zone"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(
            self,
            "direction",
            self.direction if isinstance(self.direction, BalancingDirection) else BalancingDirection(str(self.direction)),
        )
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow")
        object.__setattr__(self, "facility_id", _opt_text(self.facility_id, "facility_id"))
        object.__setattr__(self, "system_operator_reference", _opt_text(self.system_operator_reference, "system_operator_reference"))
        object.__setattr__(self, "action_type", _opt_text(self.action_type, "action_type"))
        if self.balancing_price is not None:
            # Balancing prices may be negative in power/gas markets
            object.__setattr__(self, "balancing_price", _exact_decimal(self.balancing_price, "balancing_price"))
            object.__setattr__(self, "currency", _normalize_currency(self.currency or "", "currency"))
        else:
            object.__setattr__(
                self,
                "currency",
                _normalize_currency(self.currency, "currency") if self.currency is not None else None,
            )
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


def create_balancing_action(
    balancing_id: str,
    *,
    balancing_zone: str,
    commodity: str,
    direction: BalancingDirection | str,
    quantity: Decimal | int | str,
    unit: str,
    interval: ObservationWindow,
    **kwargs: Any,
) -> BalancingActionObservation:
    """Create an immutable :class:`BalancingActionObservation`."""
    return BalancingActionObservation(
        balancing_id=balancing_id,
        balancing_zone=balancing_zone,
        commodity=commodity,
        direction=direction,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        interval=interval,
        **kwargs,
    )

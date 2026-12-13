"""Core composite trade convention types."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import ConventionFamily
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .allocation import AllocationConvention
from .direction import CANONICAL_DIRECTION_CONVENTION, DirectionConvention
from .execution import ExecutionConvention
from .fees import TradeFeeScheduleConvention
from .quantity_sign import QuantitySignConvention
from .trade_date import TradeDateConvention
from .transaction_type import TransactionTypeConvention

__all__ = [
    "TradeContext",
    "TradeConvention",
    "TradeReference",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class TradeReference:
    """Explicit identifier and optional version for a trade convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class TradeContext:
    """Contextual inputs for resolving trade conventions."""

    trade_id: str | None = None
    commodity: str | None = None
    venue_id: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    as_of: date | datetime | UTCTimestamp | None = None
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trade_id", _opt_text(self.trade_id, "trade_id"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        object.__setattr__(self, "venue_id", _opt_text(self.venue_id, "venue_id"))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.as_of is not None:
            if isinstance(self.as_of, UTCTimestamp) or type(self.as_of) is date:
                pass
            elif type(self.as_of) is datetime:
                object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))
            else:
                raise TypeError("as_of must be date, timezone-aware datetime, or UTCTimestamp")
        object.__setattr__(self, "attributes", _freeze(self.attributes))

    def to_convention_context(self) -> ConventionContext:
        effective_date: date | None = None
        as_of_dt: datetime | None = None
        if isinstance(self.as_of, UTCTimestamp):
            as_of_dt = self.as_of.value
            effective_date = self.as_of.value.date()
        elif type(self.as_of) is date:
            effective_date = self.as_of
        spec: dict[str, object] = dict(self.attributes)
        if self.trade_id is not None:
            spec["trade_id"] = self.trade_id
        return ConventionContext(
            commodity_id=self.commodity,
            exchange_id=self.venue_id,
            currency=self.currency,
            calendar_id=self.calendar_id,
            effective_date=effective_date,
            as_of=as_of_dt,
            contract_spec=spec,
        )


@dataclass(frozen=True, slots=True)
class TradeConvention:
    """Reusable bundle of trade direction, sign, execution, date, allocation, and fee conventions."""

    convention_id: ConventionId | str
    transaction_type: TransactionTypeConvention
    execution: ExecutionConvention
    version: ConventionVersion | str = "1"
    direction: DirectionConvention = CANONICAL_DIRECTION_CONVENTION
    quantity_sign: QuantitySignConvention = field(default_factory=QuantitySignConvention)
    trade_date: TradeDateConvention = field(default_factory=TradeDateConvention)
    allocation: AllocationConvention | None = None
    fees: TradeFeeScheduleConvention | None = None
    effective_period: EffectivePeriod = field(default_factory=EffectivePeriod)
    metadata: ConventionMetadata = field(default_factory=ConventionMetadata)
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        if not isinstance(self.transaction_type, TransactionTypeConvention):
            raise TypeError("transaction_type must be a TransactionTypeConvention")
        if not isinstance(self.execution, ExecutionConvention):
            raise TypeError("execution must be an ExecutionConvention")
        if not isinstance(self.direction, DirectionConvention):
            raise TypeError("direction must be a DirectionConvention")
        if not isinstance(self.quantity_sign, QuantitySignConvention):
            raise TypeError("quantity_sign must be a QuantitySignConvention")
        if not isinstance(self.trade_date, TradeDateConvention):
            raise TypeError("trade_date must be a TradeDateConvention")
        if self.allocation is not None and not isinstance(self.allocation, AllocationConvention):
            raise TypeError("allocation must be an AllocationConvention")
        if self.fees is not None and not isinstance(self.fees, TradeFeeScheduleConvention):
            raise TypeError("fees must be a TradeFeeScheduleConvention")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be a ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def family(self) -> ConventionFamily:
        return ConventionFamily.TRADE

    @property
    def reference(self) -> TradeReference:
        return TradeReference(self.convention_id, self.version)

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)

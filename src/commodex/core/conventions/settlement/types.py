"""Core immutable types for settlement conventions, rules, obligations and results.

Monetary and physical settlement obligations are modelled as distinct typed
records (:class:`CashObligation` and :class:`PhysicalObligation`) sharing the
abstract :class:`SettlementObligation` base, rather than a single record with
mutually exclusive nullable fields.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ..enums import RoundingMode
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .enums import SettlementEvent, SettlementMethod

__all__ = [
    "CashObligation",
    "PhysicalObligation",
    "SettlementAdjustment",
    "SettlementContext",
    "SettlementConvention",
    "SettlementCurrencyRule",
    "SettlementElection",
    "SettlementEvent",
    "SettlementInstruction",
    "SettlementMethod",
    "SettlementObligation",
    "SettlementPeriod",
    "SettlementPriceRule",
    "SettlementQuantityRule",
    "SettlementReference",
    "SettlementResult",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _opt_date(value: object, name: str) -> date | None:
    if value is None:
        return None
    return _exact_date(value, name)


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class SettlementReference:
    """Explicit identifier and optional version for a settlement convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        """Convert to a generic :class:`ConventionReference`."""
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class SettlementPeriod:
    """Half-open ``[start, end)`` settlement calculation or delivery window."""

    start: date
    end: date
    calendar_id: str | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        start = _exact_date(self.start, "start")
        end = _exact_date(self.end, "end")
        if start >= end:
            raise ValueError("SettlementPeriod end must follow start")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "label", _opt_text(self.label, "label"))

    def contains(self, day: date) -> bool:
        """Return whether ``day`` falls inside the half-open ``[start, end)`` interval."""
        target = _exact_date(day, "day")
        return self.start <= target < self.end

    def to_date_range(self) -> DateRange:
        """Convert to a half-open calendar :class:`DateRange`."""
        return DateRange(self.start, self.end)


@dataclass(frozen=True, slots=True)
class SettlementPriceRule:
    """Contractual rule describing how the settlement price is determined."""

    rule_type: str
    benchmark_id: str | None = None
    price_unit: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_type", _text(self.rule_type, "rule_type"))
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "price_unit", _opt_text(self.price_unit, "price_unit"))
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementQuantityRule:
    """Contractual rule describing how the settlement quantity is determined."""

    quantity_unit: str
    basis: str = "contracted"
    contract_size: Decimal | int | None = None
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "basis", _text(self.basis, "basis"))
        if self.contract_size is not None:
            object.__setattr__(
                self,
                "contract_size",
                _decimal(self.contract_size, "contract_size", allow_negative=False, allow_zero=False),
            )
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementCurrencyRule:
    """Contractual rule governing settlement currency, FX conversion and rounding."""

    settlement_currency: str
    quote_currency: str | None = None
    fx_benchmark_id: str | None = None
    fx_fixing_offset_days: int = 0
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "settlement_currency", _text(self.settlement_currency, "settlement_currency")
        )
        object.__setattr__(
            self, "quote_currency", _opt_text(self.quote_currency, "quote_currency")
        )
        object.__setattr__(
            self, "fx_benchmark_id", _opt_text(self.fx_benchmark_id, "fx_benchmark_id")
        )
        _exact_int(self.fx_fixing_offset_days, "fx_fixing_offset_days")
        object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            _exact_int(self.decimal_places, "decimal_places", allow_negative=False)
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementConvention:
    """Declarative specification of a settlement mechanism and its contractual rules."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    method: SettlementMethod | str
    event: SettlementEvent | str = SettlementEvent.FINAL_SETTLEMENT
    price_rule: SettlementPriceRule | None = None
    quantity_rule: SettlementQuantityRule | None = None
    currency_rule: SettlementCurrencyRule | None = None
    calendar_id: str | None = None
    settlement_lag_days: int = 0
    allow_netting: bool = False
    allow_provisional: bool = False
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "method", SettlementMethod(self.method))
        object.__setattr__(self, "event", SettlementEvent(self.event))
        if self.price_rule is not None and not isinstance(self.price_rule, SettlementPriceRule):
            raise TypeError("price_rule must be a SettlementPriceRule")
        if self.quantity_rule is not None and not isinstance(
            self.quantity_rule, SettlementQuantityRule
        ):
            raise TypeError("quantity_rule must be a SettlementQuantityRule")
        if self.currency_rule is not None and not isinstance(
            self.currency_rule, SettlementCurrencyRule
        ):
            raise TypeError("currency_rule must be a SettlementCurrencyRule")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        _exact_int(self.settlement_lag_days, "settlement_lag_days", allow_negative=False)
        _exact_bool(self.allow_netting, "allow_netting")
        _exact_bool(self.allow_provisional, "allow_provisional")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` for this convention."""
        return SettlementReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class SettlementContext:
    """Contextual inputs for resolving or applying a settlement convention."""

    contract_id: str | None = None
    event: SettlementEvent | str | None = None
    valuation_date: date | None = None
    settlement_date: date | None = None
    delivery_period: SettlementPeriod | DeliveryPeriod | None = None
    settlement_period: SettlementPeriod | None = None
    commodity_id: str | None = None
    delivery_location: str | None = None
    currency: str | None = None
    calendar_id: str | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "contract_id", _opt_text(self.contract_id, "contract_id"))
        if self.event is not None:
            object.__setattr__(self, "event", SettlementEvent(self.event))
        _opt_date(self.valuation_date, "valuation_date")
        _opt_date(self.settlement_date, "settlement_date")
        if self.delivery_period is not None and not isinstance(
            self.delivery_period, (SettlementPeriod, DeliveryPeriod)
        ):
            raise TypeError("delivery_period must be a SettlementPeriod or DeliveryPeriod")
        if self.settlement_period is not None and not isinstance(
            self.settlement_period, SettlementPeriod
        ):
            raise TypeError("settlement_period must be a SettlementPeriod")
        object.__setattr__(self, "commodity_id", _opt_text(self.commodity_id, "commodity_id"))
        object.__setattr__(
            self, "delivery_location", _opt_text(self.delivery_location, "delivery_location")
        )
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementObligation(ABC):
    """Abstract base for typed settlement obligations.

    Instantiate :class:`CashObligation` for monetary discharge or
    :class:`PhysicalObligation` for physical delivery obligations.
    """

    obligation_id: str
    contract_id: str
    payer_id: str
    receiver_id: str
    due_date: date
    convention_id: ConventionId | str
    reference_version: ConventionVersion | str

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "payer_id", _text(self.payer_id, "payer_id"))
        object.__setattr__(self, "receiver_id", _text(self.receiver_id, "receiver_id"))
        _exact_date(self.due_date, "due_date")
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "reference_version", ConventionVersion(self.reference_version))

    @property
    @abstractmethod
    def obligation_type(self) -> Literal["cash", "physical"]:
        """Return whether this obligation is monetary (``'cash'``) or ``'physical'``."""

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` that produced this obligation."""
        return SettlementReference(self.convention_id, self.reference_version)


@dataclass(frozen=True, slots=True)
class CashObligation(SettlementObligation):
    """Typed monetary settlement obligation without nullable physical fields."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        SettlementObligation.__post_init__(self)
        object.__setattr__(
            self, "amount", _decimal(self.amount, "amount", allow_negative=False)
        )
        object.__setattr__(self, "currency", _text(self.currency, "currency"))

    @property
    def obligation_type(self) -> Literal["cash"]:
        return "cash"


@dataclass(frozen=True, slots=True)
class PhysicalObligation(SettlementObligation):
    """Typed physical commodity delivery obligation without nullable monetary fields."""

    quantity: Decimal
    quantity_unit: str
    commodity_id: str
    delivery_location: str
    delivery_period: SettlementPeriod | DeliveryPeriod

    def __post_init__(self) -> None:
        SettlementObligation.__post_init__(self)
        object.__setattr__(
            self, "quantity", _decimal(self.quantity, "quantity", allow_negative=False)
        )
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "commodity_id", _text(self.commodity_id, "commodity_id"))
        object.__setattr__(
            self, "delivery_location", _text(self.delivery_location, "delivery_location")
        )
        if not isinstance(self.delivery_period, (SettlementPeriod, DeliveryPeriod)):
            raise TypeError("delivery_period must be a SettlementPeriod or DeliveryPeriod")

    @property
    def obligation_type(self) -> Literal["physical"]:
        return "physical"


@dataclass(frozen=True, slots=True)
class SettlementAdjustment:
    """Signed monetary and/or physical adjustment applied to a settlement."""

    adjustment_id: str
    adjustment_type: str
    amount: Decimal | None = None
    currency: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    reason: str | None = None
    effective_date: date | None = None
    reference_obligation_id: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjustment_id", _text(self.adjustment_id, "adjustment_id"))
        object.__setattr__(
            self, "adjustment_type", _text(self.adjustment_type, "adjustment_type")
        )
        if self.amount is not None:
            object.__setattr__(self, "amount", _decimal(self.amount, "amount"))
            object.__setattr__(self, "currency", _text(self.currency, "currency"))
        elif self.currency is not None:
            raise ValueError("currency requires amount to be specified")
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _decimal(self.quantity, "quantity"))
            object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        elif self.quantity_unit is not None:
            raise ValueError("quantity_unit requires quantity to be specified")
        if self.amount is None and self.quantity is None:
            raise ValueError("SettlementAdjustment must specify amount, quantity, or both")
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        _opt_date(self.effective_date, "effective_date")
        object.__setattr__(
            self,
            "reference_obligation_id",
            _opt_text(self.reference_obligation_id, "reference_obligation_id"),
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementInstruction:
    """Contractual discharge instruction linked to a settlement obligation."""

    instruction_id: str
    obligation_id: str
    contract_id: str
    method: SettlementMethod | str
    event: SettlementEvent | str
    due_date: date
    payer_id: str
    receiver_id: str
    convention_id: ConventionId | str
    reference_version: ConventionVersion | str
    delivery_location: str | None = None
    currency: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "instruction_id", _text(self.instruction_id, "instruction_id"))
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(self, "method", SettlementMethod(self.method))
        object.__setattr__(self, "event", SettlementEvent(self.event))
        _exact_date(self.due_date, "due_date")
        object.__setattr__(self, "payer_id", _text(self.payer_id, "payer_id"))
        object.__setattr__(self, "receiver_id", _text(self.receiver_id, "receiver_id"))
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "reference_version", ConventionVersion(self.reference_version))
        object.__setattr__(
            self, "delivery_location", _opt_text(self.delivery_location, "delivery_location")
        )
        object.__setattr__(self, "currency", _opt_text(self.currency, "currency"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` for this instruction."""
        return SettlementReference(self.convention_id, self.reference_version)


@dataclass(frozen=True, slots=True)
class SettlementElection:
    """Contractual election resolving an optional or alternative settlement method."""

    election_id: str
    contract_id: str
    electing_party_id: str
    elected_method: SettlementMethod | str
    election_date: date
    effective_date: date | None = None
    reason: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "election_id", _text(self.election_id, "election_id"))
        object.__setattr__(self, "contract_id", _text(self.contract_id, "contract_id"))
        object.__setattr__(
            self, "electing_party_id", _text(self.electing_party_id, "electing_party_id")
        )
        method = SettlementMethod(self.elected_method)
        if method is SettlementMethod.OPTIONAL:
            raise ValueError("elected_method must resolve to a concrete SettlementMethod")
        object.__setattr__(self, "elected_method", method)
        _exact_date(self.election_date, "election_date")
        _opt_date(self.effective_date, "effective_date")
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class SettlementResult:
    """Structured outcome of applying a settlement convention to a settlement event."""

    convention_id: ConventionId | str
    reference_version: ConventionVersion | str
    event: SettlementEvent | str
    method: SettlementMethod | str
    settlement_date: date
    obligations: Iterable[SettlementObligation] = ()
    adjustments: Iterable[SettlementAdjustment] = ()
    instructions: Iterable[SettlementInstruction] = ()
    election: SettlementElection | None = None
    is_provisional: bool = False
    settlement_period: SettlementPeriod | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "reference_version", ConventionVersion(self.reference_version))
        object.__setattr__(self, "event", SettlementEvent(self.event))
        object.__setattr__(self, "method", SettlementMethod(self.method))
        _exact_date(self.settlement_date, "settlement_date")
        obligations = tuple(self.obligations)
        if not all(isinstance(item, SettlementObligation) for item in obligations):
            raise TypeError("obligations must contain SettlementObligation instances")
        object.__setattr__(self, "obligations", obligations)
        adjustments = tuple(self.adjustments)
        if not all(isinstance(item, SettlementAdjustment) for item in adjustments):
            raise TypeError("adjustments must contain SettlementAdjustment instances")
        object.__setattr__(self, "adjustments", adjustments)
        instructions = tuple(self.instructions)
        if not all(isinstance(item, SettlementInstruction) for item in instructions):
            raise TypeError("instructions must contain SettlementInstruction instances")
        object.__setattr__(self, "instructions", instructions)
        if self.election is not None and not isinstance(self.election, SettlementElection):
            raise TypeError("election must be a SettlementElection")
        _exact_bool(self.is_provisional, "is_provisional")
        if self.settlement_period is not None and not isinstance(
            self.settlement_period, SettlementPeriod
        ):
            raise TypeError("settlement_period must be a SettlementPeriod")
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` used for this result."""
        return SettlementReference(self.convention_id, self.reference_version)

    @property
    def cash_obligations(self) -> tuple[CashObligation, ...]:
        """Return all monetary obligations in this settlement result."""
        return tuple(item for item in self.obligations if isinstance(item, CashObligation))

    @property
    def physical_obligations(self) -> tuple[PhysicalObligation, ...]:
        """Return all physical delivery obligations in this settlement result."""
        return tuple(item for item in self.obligations if isinstance(item, PhysicalObligation))

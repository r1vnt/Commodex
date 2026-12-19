"""Commodity instrument quantity models, resolution, scaling, and Core Units integration (Section 15).

Supports fixed lot quantities, rate-based delivery quantities over Core Calendar
periods (including DST-aware delivery hours), profiled time-varying schedules,
variable/nominated/metered quantities, index multipliers, entitlements,
composite baskets, registered formulas, contingent quantities, amortising /
accreting schedules, and explicitly open/unlimited quantities.

Core invariant: an unresolved contractual quantity MUST NEVER be silently
treated as zero.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal, getcontext
from enum import StrEnum
from fractions import Fraction
from typing import Any, Literal, Self

from ...core.calendar.types import DateRange, DeliveryPeriod
from ...core.conventions.day_count import count_delivery_days, count_delivery_hours
from ...core.conventions.quantity import LotSizeRule
from ...core.units.conversions import convert as _core_convert
from ...core.units.precision import decimal_precision
from ...core.units.registry import parse_unit
from ...core.units.types import PhysicalQuantity
from ..specifications.identifiers import CommodityId, _text
from .base import BaseInstrument
from .context import (
    InstrumentQuantityContext,
    _coerce_date,
    _coerce_decimal,
    _coerce_ratio,
    _freeze_mapping,
    _opt_text,
)
from .enums import ValidationSeverity
from .exceptions import InvalidInstrumentQuantityError, UnresolvedInstrumentQuantityError, _chain_errors
from .terms import QuantityTerms
from .types import (
    InstrumentQuantity,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _decode_value,
    _encode_value,
)

__all__ = (
    # Section 15.1 & 15.5 enums
    "QuantityModel",
    "QuantityState",
    # Supporting records
    "QuantityProfileSlice",
    "QuantityScheduleEntry",
    "QuantityRequirement",
    "ResolvedQuantity",
    # Section 15.2 quantity model abstractions
    "BaseQuantityModel",
    "FixedQuantity",
    "RateQuantity",
    "ProfiledQuantity",
    "VariableQuantity",
    "NominatedQuantity",
    "MeteredQuantity",
    "IndexMultiplierQuantity",
    "EntitlementQuantity",
    "CompositeQuantity",
    "FormulaQuantity",
    "ContingentQuantity",
    "ScheduledQuantity",
    "UnlimitedQuantity",
    # Section 15.6 — All 12 required public functions
    "get_quantity_type",
    "get_nominal_quantity",
    "get_minimum_quantity",
    "get_maximum_quantity",
    "resolve_contract_quantity",
    "resolve_delivery_quantity",
    "scale_quantity",
    "convert_quantity",
    "get_quantity_profile",
    "get_quantity_requirements",
    "validate_quantity",
    "validate_quantity_dimensions",
)


class QuantityModel(StrEnum):
    """Supported commodity instrument quantity models (Section 15.1)."""

    FIXED = "fixed"
    RATE_BASED = "rate_based"
    PROFILED = "profiled"
    VARIABLE = "variable"
    NOMINATED = "nominated"
    METERED = "metered"
    INDEX_MULTIPLIER = "index_multiplier"
    ENTITLEMENT = "entitlement"
    BASKET = "basket"
    FORMULA_BASED = "formula_based"
    CONTINGENT = "contingent"
    AMORTISING = "amortising"
    ACCRETING = "accreting"
    UNLIMITED = "unlimited"


class QuantityState(StrEnum):
    """Distinct contractual and operational quantity states (Section 15.5)."""

    NOMINAL = "nominal"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    SCHEDULED = "scheduled"
    NOMINATED = "nominated"
    CONFIRMED = "confirmed"
    METERED = "metered"
    ALLOCATED = "allocated"
    ACCEPTED = "accepted"
    SETTLED = "settled"
    OUTSTANDING = "outstanding"


def _mul_exact(value: Decimal, factor: Decimal | Fraction) -> Decimal:
    if isinstance(factor, Decimal):
        digits = len(value.as_tuple().digits) + len(factor.as_tuple().digits)
        if digits <= getcontext().prec:
            return value * factor
        with decimal_precision(digits):
            return value * factor
    return (value * Decimal(factor.numerator)) / Decimal(factor.denominator)


def _mul_ratio(left: Decimal | Fraction, right: Decimal | Fraction) -> Decimal | Fraction:
    if isinstance(left, Fraction) or isinstance(right, Fraction):
        return Fraction(left) * Fraction(right)
    return _mul_exact(left, right)


def _try_physical(amount: Decimal, unit: str, commodity_id: CommodityId | None = None) -> PhysicalQuantity | None:
    try:
        parse_unit(unit)
    except Exception:
        return None
    return PhysicalQuantity(amount, unit, commodity_id=str(commodity_id) if commodity_id is not None else None)


def _resolve_duration(
    duration_unit: str,
    *,
    delivery_period: DeliveryPeriod | None = None,
    delivery_start: date | None = None,
    delivery_end: date | None = None,
    timezone: str = "UTC",
    commodity: str = "POWER",
) -> Decimal | None:
    """Resolve exact duration in ``duration_unit`` via Core Calendar (DST-aware for hours)."""
    period = delivery_period
    if period is None and delivery_start is not None and delivery_end is not None:
        # Half-open DateRange [start, end_exclusive)
        # Treat delivery_end as inclusive civil date if delivery_end >= delivery_start -> add 1 day for half-open DateRange
        from datetime import timedelta

        period = DeliveryPeriod(
            interval=DateRange(delivery_start, delivery_end + timedelta(days=1)),
            timezone=timezone,
            commodity=commodity,
        )
    if period is None:
        return None

    du = duration_unit.strip().lower()
    if du in {"hour", "hours", "h", "hr", "hrs"}:
        return Decimal(count_delivery_hours(period))
    if du in {"day", "days", "d"}:
        return Decimal(count_delivery_days(period))
    if du in {"half_hour", "half_hours", "hh"}:
        return Decimal(count_delivery_hours(period)) * Decimal("2")
    if du in {"quarter_hour", "quarter_hours", "qh"}:
        return Decimal(count_delivery_hours(period)) * Decimal("4")
    raise InvalidInstrumentQuantityError(f"Unsupported duration_unit {duration_unit!r} for calendar duration resolution")


# ---------------------------------------------------------------------------
# Supporting immutable records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityProfileSlice:
    """Single time-dependent rate slice ``R_i`` over duration ``Delta t_i`` (Section 15.4)."""

    start_date: date | None = None
    end_date: date | None = None
    rate: Decimal
    duration: Decimal | None = None
    rate_unit: str
    duration_unit: str = "hour"
    output_unit: str
    timezone: str = "UTC"
    label: str = ""

    def __post_init__(self) -> None:
        sd = _coerce_date(self.start_date, "start_date")
        ed = _coerce_date(self.end_date, "end_date")
        if sd is not None and ed is not None and ed < sd:
            raise InvalidInstrumentQuantityError("end_date cannot precede start_date")
        object.__setattr__(self, "start_date", sd)
        object.__setattr__(self, "end_date", ed)
        r = _coerce_decimal(self.rate, "rate")
        if r is None or r < Decimal("0"):
            raise InvalidInstrumentQuantityError("rate must be a non-negative Decimal")
        object.__setattr__(self, "rate", r)
        dur = _coerce_decimal(self.duration, "duration")
        if dur is not None and dur < Decimal("0"):
            raise InvalidInstrumentQuantityError("duration must be non-negative")
        object.__setattr__(self, "duration", dur)
        object.__setattr__(self, "rate_unit", _text(self.rate_unit, "rate_unit"))
        object.__setattr__(self, "duration_unit", _text(self.duration_unit, "duration_unit").lower())
        object.__setattr__(self, "output_unit", _text(self.output_unit, "output_unit"))
        object.__setattr__(self, "timezone", _text(self.timezone, "timezone"))
        if not isinstance(self.label, str):
            raise TypeError("label must be a string")

    def resolve_quantity(self) -> Decimal:
        dur = self.duration
        if dur is None:
            dur = _resolve_duration(
                self.duration_unit,
                delivery_start=self.start_date,
                delivery_end=self.end_date,
                timezone=self.timezone,
            )
        if dur is None:
            raise UnresolvedInstrumentQuantityError(
                f"Cannot resolve QuantityProfileSlice {self.label!r}: neither duration nor start_date/end_date supplied"
            )
        return self.rate * dur


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityScheduleEntry:
    """Single dated quantity entry in an amortising, accreting, or custom schedule."""

    effective_date: date
    quantity: Decimal

    def __post_init__(self) -> None:
        ed = _coerce_date(self.effective_date, "effective_date")
        if ed is None:
            raise InvalidInstrumentQuantityError("effective_date is required on QuantityScheduleEntry")
        object.__setattr__(self, "effective_date", ed)
        q = _coerce_decimal(self.quantity, "quantity")
        if q is None or q < Decimal("0"):
            raise InvalidInstrumentQuantityError("quantity must be a non-negative Decimal")
        object.__setattr__(self, "quantity", q)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityRequirement:
    """Declarative input requirement needed to resolve a contractual quantity."""

    requirement_id: str
    requirement_type: str
    state: QuantityState
    required: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "requirement_type", _text(self.requirement_type, "requirement_type").lower())
        st = self.state if isinstance(self.state, QuantityState) else QuantityState(str(self.state).strip().lower())
        object.__setattr__(self, "state", st)
        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedQuantity:
    """Resolved immutable contractual or delivery quantity with unit-aware backing."""

    amount: Decimal
    unit: str
    model: QuantityModel
    state: QuantityState = QuantityState.NOMINAL
    physical_quantity: PhysicalQuantity | None = None
    commodity_id: CommodityId | None = None
    component_breakdown: tuple[tuple[str, Decimal, str], ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        amt = _coerce_decimal(self.amount, "amount")
        if amt is None:
            raise InvalidInstrumentQuantityError("ResolvedQuantity requires an explicit finite Decimal amount")
        object.__setattr__(self, "amount", amt)
        unit = _text(self.unit, "unit")
        object.__setattr__(self, "unit", unit)
        m = self.model if isinstance(self.model, QuantityModel) else QuantityModel(str(self.model).strip().lower())
        object.__setattr__(self, "model", m)
        st = self.state if isinstance(self.state, QuantityState) else QuantityState(str(self.state).strip().lower())
        object.__setattr__(self, "state", st)
        comm = CommodityId(self.commodity_id) if self.commodity_id is not None else None
        object.__setattr__(self, "commodity_id", comm)
        if self.physical_quantity is None and amt >= Decimal("0"):
            object.__setattr__(self, "physical_quantity", _try_physical(amt, unit, comm))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata", check_forbidden=False))


# ---------------------------------------------------------------------------
# Section 15.2 — Quantity Model Abstractions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BaseQuantityModel(ABC):
    """Abstract immutable base for all commodity quantity models."""

    unit: str
    commodity_id: CommodityId | None = None
    minimum_quantity: Decimal | None = None
    maximum_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        lo = _coerce_decimal(self.minimum_quantity, "minimum_quantity")
        hi = _coerce_decimal(self.maximum_quantity, "maximum_quantity")
        if lo is not None and lo < Decimal("0"):
            raise InvalidInstrumentQuantityError("minimum_quantity must be non-negative")
        if hi is not None and hi < Decimal("0"):
            raise InvalidInstrumentQuantityError("maximum_quantity must be non-negative")
        if lo is not None and hi is not None and lo > hi:
            raise InvalidInstrumentQuantityError("minimum_quantity cannot exceed maximum_quantity")
        object.__setattr__(self, "minimum_quantity", lo)
        object.__setattr__(self, "maximum_quantity", hi)

    @property
    @abstractmethod
    def quantity_model(self) -> QuantityModel: ...

    @abstractmethod
    def resolve(
        self,
        *,
        context: InstrumentQuantityContext | None = None,
        delivery_period: DeliveryPeriod | None = None,
        inputs: Mapping[str, Any] | None = None,
        formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
    ) -> ResolvedQuantity: ...

    def _check_bounds(self, amount: Decimal) -> None:
        if self.minimum_quantity is not None and amount < self.minimum_quantity:
            raise InvalidInstrumentQuantityError(
                f"Resolved quantity {amount} {self.unit} is below contractual minimum {self.minimum_quantity}"
            )
        if self.maximum_quantity is not None and amount > self.maximum_quantity:
            raise InvalidInstrumentQuantityError(
                f"Resolved quantity {amount} {self.unit} exceeds contractual maximum {self.maximum_quantity}"
            )


@dataclass(frozen=True, kw_only=True, init=False)
class FixedQuantity(BaseQuantityModel):
    """Fixed contractual quantity: ``Q = lot_count * quantity_per_lot`` (Section 15.3)."""

    def __init__(
        self, *, unit: str, amount: Decimal | None = None,
        quantity_per_lot: Decimal | None = None, lot_count: Decimal | Fraction = Decimal("1"),
        commodity_id: CommodityId | None = None, minimum_quantity: Decimal | None = None,
        maximum_quantity: Decimal | None = None,
    ):
        if amount is not None:
            if quantity_per_lot is not None or lot_count != 1:
                raise InvalidInstrumentQuantityError("Supply either amount or lot terms")
            quantity_per_lot = amount
        object.__setattr__(self, "quantity_per_lot", quantity_per_lot)
        object.__setattr__(self, "lot_count", lot_count)
        super().__init__(unit=unit, commodity_id=commodity_id,
                         minimum_quantity=minimum_quantity, maximum_quantity=maximum_quantity)

    @classmethod
    def from_lot_rule(cls, rule: LotSizeRule, *, lots: Decimal = Decimal("1")):
        rule.lots_to_quantity(lots)  # Core enforces the fractional lot policy.
        return cls(quantity_per_lot=rule.lot_size, lot_count=lots,
                   unit=rule.quantity_unit, commodity_id=rule.commodity_id)

    @property
    def amount(self) -> Decimal:
        return self.total_quantity

    quantity_per_lot: Decimal
    lot_count: Decimal | Fraction = Decimal("1")

    def __post_init__(self) -> None:
        super().__post_init__()
        qpl = _coerce_decimal(self.quantity_per_lot, "quantity_per_lot")
        if qpl is None or qpl < Decimal("0"):
            raise InvalidInstrumentQuantityError("quantity_per_lot must be a non-negative Decimal")
        lc = _coerce_ratio(self.lot_count, "lot_count")
        if lc is None or lc <= 0:
            raise InvalidInstrumentQuantityError("lot_count must be strictly positive")
        object.__setattr__(self, "quantity_per_lot", qpl)
        object.__setattr__(self, "lot_count", lc)

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.FIXED

    @property
    def total_quantity(self) -> Decimal:
        return _mul_exact(self.quantity_per_lot, self.lot_count)

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        total = self.total_quantity
        self._check_bounds(total)
        return ResolvedQuantity(
            amount=total,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            metadata={"lot_count": self.lot_count, "quantity_per_lot": self.quantity_per_lot},
        )


@dataclass(frozen=True, kw_only=True)
class RateQuantity(BaseQuantityModel):
    """Rate-based delivery quantity: ``Q = (contract_count * rate_per_contract) * duration`` (Section 15.4)."""

    rate_per_contract: Decimal
    rate_unit: str
    duration_unit: str = "hour"
    contract_count: Decimal | Fraction = Decimal("1")
    delivery_period: DeliveryPeriod | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    timezone: str = "UTC"
    duration_override: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        rpc = _coerce_decimal(self.rate_per_contract, "rate_per_contract")
        if rpc is None or rpc < Decimal("0"):
            raise InvalidInstrumentQuantityError("rate_per_contract must be non-negative")
        cc = _coerce_ratio(self.contract_count, "contract_count")
        if cc is None or cc <= 0:
            raise InvalidInstrumentQuantityError("contract_count must be strictly positive")
        object.__setattr__(self, "rate_per_contract", rpc)
        object.__setattr__(self, "rate_unit", _text(self.rate_unit, "rate_unit"))
        object.__setattr__(self, "duration_unit", _text(self.duration_unit, "duration_unit").lower())
        object.__setattr__(self, "contract_count", cc)
        ds = _coerce_date(self.delivery_start, "delivery_start")
        de = _coerce_date(self.delivery_end, "delivery_end")
        if ds is not None and de is not None and de < ds:
            raise InvalidInstrumentQuantityError("delivery_end cannot precede delivery_start")
        object.__setattr__(self, "delivery_start", ds)
        object.__setattr__(self, "delivery_end", de)
        object.__setattr__(self, "timezone", _text(self.timezone, "timezone"))
        dur_ov = _coerce_decimal(self.duration_override, "duration_override")
        if dur_ov is not None and dur_ov < Decimal("0"):
            raise InvalidInstrumentQuantityError("duration_override must be non-negative")
        object.__setattr__(self, "duration_override", dur_ov)

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.RATE_BASED

    @property
    def contractual_rate(self) -> Decimal:
        return _mul_exact(self.rate_per_contract, self.contract_count)

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        dur = self.duration_override
        if dur is None and inputs and "duration" in inputs:
            dur = _coerce_decimal(inputs["duration"], "duration")
        if dur is None:
            eff_period = delivery_period or self.delivery_period
            eff_start = (
                context.delivery_period_start
                if (context is not None and context.delivery_period_start is not None)
                else self.delivery_start
            )
            eff_end = (
                context.delivery_period_end
                if (context is not None and context.delivery_period_end is not None)
                else self.delivery_end
            )
            dur = _resolve_duration(
                self.duration_unit,
                delivery_period=eff_period,
                delivery_start=eff_start,
                delivery_end=eff_end,
                timezone=self.timezone,
                commodity=str(self.commodity_id or "POWER"),
            )
        if dur is None:
            raise UnresolvedInstrumentQuantityError(
                "Cannot resolve RateQuantity: supply delivery_period, delivery_start/delivery_end, or duration"
            )
        total = _mul_exact(self.contractual_rate, dur)
        self._check_bounds(total)
        return ResolvedQuantity(
            amount=total,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.SCHEDULED,
            commodity_id=self.commodity_id,
            metadata={
                "contractual_rate": self.contractual_rate,
                "rate_unit": self.rate_unit,
                "duration": dur,
                "duration_unit": self.duration_unit,
            },
        )


@dataclass(frozen=True, kw_only=True)
class ProfiledQuantity(BaseQuantityModel):
    """Time-dependent profiled delivery quantity: ``Q = sum(R_i * Delta t_i)`` (Section 15.4)."""

    slices: tuple[QuantityProfileSlice, ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        sl = tuple(self.slices)
        if not sl:
            raise InvalidInstrumentQuantityError("ProfiledQuantity requires at least one QuantityProfileSlice")
        if any(not isinstance(s, QuantityProfileSlice) for s in sl):
            raise TypeError("slices must contain QuantityProfileSlice instances")
        object.__setattr__(self, "slices", sl)

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.PROFILED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        total = Decimal("0")
        for s in self.slices:
            if s.output_unit.lower() != self.unit.lower():
                raise InvalidInstrumentQuantityError(
                    f"Slice output_unit {s.output_unit!r} does not match ProfiledQuantity unit {self.unit!r}"
                )
            total += s.resolve_quantity()
        self._check_bounds(total)
        return ResolvedQuantity(
            amount=total,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.SCHEDULED,
            commodity_id=self.commodity_id,
            metadata={"slice_count": len(self.slices)},
        )


@dataclass(frozen=True, kw_only=True)
class VariableQuantity(BaseQuantityModel):
    """Variable quantity determined by explicitly supplied contractual inputs."""

    nominal_quantity: Decimal | None = None
    input_key: str = "quantity"

    def __post_init__(self) -> None:
        super().__post_init__()
        nq = _coerce_decimal(self.nominal_quantity, "nominal_quantity")
        if nq is not None and nq < Decimal("0"):
            raise InvalidInstrumentQuantityError("nominal_quantity must be non-negative")
        object.__setattr__(self, "nominal_quantity", nq)
        object.__setattr__(self, "input_key", _text(self.input_key, "input_key"))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.VARIABLE

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        raw: Any = None
        if inputs is not None and self.input_key in inputs:
            raw = inputs[self.input_key]
        elif context is not None and self.input_key in context.quantity_overrides:
            raw = context.quantity_overrides[self.input_key]
        if raw is None:
            raise UnresolvedInstrumentQuantityError(
                f"Unresolved VariableQuantity: required input {self.input_key!r} not supplied "
                f"(unresolved quantities are never silently treated as zero)"
            )
        amt = _coerce_decimal(raw, self.input_key)
        assert amt is not None
        self._check_bounds(amt)
        return ResolvedQuantity(
            amount=amt,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
        )


@dataclass(frozen=True, kw_only=True)
class NominatedQuantity(BaseQuantityModel):
    """Quantity determined by externally supplied contractual nominations."""

    contracted_quantity: Decimal | None = None
    input_key: str = "nominated_quantity"

    def __post_init__(self) -> None:
        super().__post_init__()
        cq = _coerce_decimal(self.contracted_quantity, "contracted_quantity")
        if cq is not None and cq < Decimal("0"):
            raise InvalidInstrumentQuantityError("contracted_quantity must be non-negative")
        object.__setattr__(self, "contracted_quantity", cq)
        object.__setattr__(self, "input_key", _text(self.input_key, "input_key"))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.NOMINATED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        raw: Any = None
        if inputs is not None and self.input_key in inputs:
            raw = inputs[self.input_key]
        elif context is not None and context.nominated_quantity is not None:
            raw = context.nominated_quantity
        elif context is not None and self.input_key in context.quantity_overrides:
            raw = context.quantity_overrides[self.input_key]
        if raw is None:
            raise UnresolvedInstrumentQuantityError(
                f"Unresolved NominatedQuantity: nomination {self.input_key!r} not supplied "
                f"(unresolved quantities are never silently treated as zero)"
            )
        amt = _coerce_decimal(raw, self.input_key)
        assert amt is not None
        self._check_bounds(amt)
        return ResolvedQuantity(
            amount=amt,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINATED,
            commodity_id=self.commodity_id,
        )


@dataclass(frozen=True, kw_only=True)
class MeteredQuantity(BaseQuantityModel):
    """Quantity determined by externally supplied physical meter measurements."""

    contracted_quantity: Decimal | None = None
    input_key: str = "metered_quantity"

    def __post_init__(self) -> None:
        super().__post_init__()
        cq = _coerce_decimal(self.contracted_quantity, "contracted_quantity")
        if cq is not None and cq < Decimal("0"):
            raise InvalidInstrumentQuantityError("contracted_quantity must be non-negative")
        object.__setattr__(self, "contracted_quantity", cq)
        object.__setattr__(self, "input_key", _text(self.input_key, "input_key"))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.METERED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        raw: Any = None
        if inputs is not None and self.input_key in inputs:
            raw = inputs[self.input_key]
        elif context is not None and self.input_key in context.quantity_overrides:
            raw = context.quantity_overrides[self.input_key]
        if raw is None:
            raise UnresolvedInstrumentQuantityError(
                f"Unresolved MeteredQuantity: physical meter observation {self.input_key!r} not supplied "
                f"(unresolved quantities are never silently treated as zero)"
            )
        amt = _coerce_decimal(raw, self.input_key)
        assert amt is not None
        self._check_bounds(amt)
        return ResolvedQuantity(
            amount=amt,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.METERED,
            commodity_id=self.commodity_id,
        )


@dataclass(frozen=True, kw_only=True)
class IndexMultiplierQuantity(BaseQuantityModel):
    """Monetary exposure per index point for index-linked derivatives."""

    multiplier: Decimal
    currency: str
    contract_count: Decimal | Fraction = Decimal("1")
    unit: str = "index_point"

    def __post_init__(self) -> None:
        super().__post_init__()
        m = _coerce_decimal(self.multiplier, "multiplier")
        if m is None or m <= Decimal("0"):
            raise InvalidInstrumentQuantityError("multiplier must be strictly positive")
        cc = _coerce_ratio(self.contract_count, "contract_count")
        if cc is None or cc <= 0:
            raise InvalidInstrumentQuantityError("contract_count must be strictly positive")
        object.__setattr__(self, "multiplier", m)
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "contract_count", cc)

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.INDEX_MULTIPLIER

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        total = _mul_exact(self.multiplier, self.contract_count)
        self._check_bounds(total)
        return ResolvedQuantity(
            amount=total,
            unit=f"{self.currency}/{self.unit}",
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            metadata={"currency": self.currency, "contract_count": self.contract_count, "multiplier": self.multiplier},
        )


@dataclass(frozen=True, kw_only=True)
class EntitlementQuantity(BaseQuantityModel):
    """Discrete number of certificates, allowances, or transferable commodity entitlements."""

    count: Decimal
    underlying_quantity_per_unit: Decimal | None = None
    underlying_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        cnt = _coerce_decimal(self.count, "count")
        if cnt is None or cnt < Decimal("0"):
            raise InvalidInstrumentQuantityError("count must be a non-negative Decimal")
        object.__setattr__(self, "count", cnt)
        uqp = _coerce_decimal(self.underlying_quantity_per_unit, "underlying_quantity_per_unit")
        if uqp is not None and uqp <= Decimal("0"):
            raise InvalidInstrumentQuantityError("underlying_quantity_per_unit must be strictly positive")
        object.__setattr__(self, "underlying_quantity_per_unit", uqp)
        object.__setattr__(self, "underlying_unit", _opt_text(self.underlying_unit, "underlying_unit"))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.ENTITLEMENT

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        self._check_bounds(self.count)
        meta: dict[str, Any] = {}
        if self.underlying_quantity_per_unit is not None and self.underlying_unit is not None:
            meta["underlying_total"] = self.count * self.underlying_quantity_per_unit
            meta["underlying_unit"] = self.underlying_unit
        return ResolvedQuantity(
            amount=self.count,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            metadata=meta,
        )


@dataclass(frozen=True, kw_only=True)
class CompositeQuantity(BaseQuantityModel):
    """Basket or multi-component quantity aggregating multiple child quantity models."""

    components: tuple[tuple[str, BaseQuantityModel, Decimal | Fraction], ...]

    def __post_init__(self) -> None:
        super().__post_init__()
        comps: list[tuple[str, BaseQuantityModel, Decimal | Fraction]] = []
        for cid, model, weight in self.components:
            if not isinstance(model, BaseQuantityModel):
                raise TypeError("CompositeQuantity component must be a BaseQuantityModel")
            w = _coerce_ratio(weight, "component weight")
            if w is None or w <= 0:
                raise InvalidInstrumentQuantityError("Component weight must be strictly positive")
            comps.append((_text(str(cid), "component_id"), model, w))
        if len(comps) < 2:
            raise InvalidInstrumentQuantityError("CompositeQuantity requires at least two components")
        object.__setattr__(self, "components", tuple(comps))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.BASKET

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        breakdown: list[tuple[str, Decimal, str]] = []
        total = Decimal("0")
        for cid, model, weight in self.components:
            res = model.resolve(
                context=context,
                delivery_period=delivery_period,
                inputs=inputs,
                formula_registry=formula_registry,
            )
            scaled = _mul_exact(res.amount, weight)
            if res.unit.lower() != self.unit.lower():
                conv = convert_quantity(
                    ResolvedQuantity(amount=scaled, unit=res.unit, model=res.model, commodity_id=res.commodity_id),
                    self.unit,
                )
                breakdown.append((cid, conv.amount, self.unit))
                total += conv.amount
            else:
                breakdown.append((cid, scaled, self.unit))
                total += scaled
        self._check_bounds(total)
        return ResolvedQuantity(
            amount=total,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            component_breakdown=tuple(breakdown),
        )


@dataclass(frozen=True, kw_only=True)
class FormulaQuantity(BaseQuantityModel):
    """Quantity determined by a registered named contractual formula (no arbitrary eval)."""

    formula_id: str
    required_inputs: tuple[str, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "formula_id", _text(self.formula_id, "formula_id"))
        if isinstance(self.required_inputs, (str, bytes)):
            raise TypeError("required_inputs must be a sequence of input names")
        object.__setattr__(
            self,
            "required_inputs",
            tuple(_text(str(i), "required_input") for i in self.required_inputs),
        )
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters", check_forbidden=True))

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.FORMULA_BASED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        if not formula_registry or self.formula_id not in formula_registry:
            raise UnresolvedInstrumentQuantityError(
                f"Unresolved FormulaQuantity: registered formula {self.formula_id!r} not supplied"
            )
        merged_inputs: dict[str, Any] = {}
        if context is not None:
            merged_inputs.update(context.quantity_overrides)
        if inputs is not None:
            merged_inputs.update(inputs)
        missing = [k for k in self.required_inputs if k not in merged_inputs]
        if missing:
            raise UnresolvedInstrumentQuantityError(f"Unresolved FormulaQuantity {self.formula_id!r}: missing input(s) {missing!r}")
        raw = formula_registry[self.formula_id](merged_inputs, dict(self.parameters))
        amt = _coerce_decimal(raw, f"formula:{self.formula_id}")
        assert amt is not None
        self._check_bounds(amt)
        return ResolvedQuantity(
            amount=amt,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            metadata={"formula_id": self.formula_id},
        )


@dataclass(frozen=True, kw_only=True)
class ContingentQuantity(BaseQuantityModel):
    """Quantity conditional on an explicitly evaluated contractual trigger/event."""

    base_quantity: BaseQuantityModel
    condition_id: str
    fallback_quantity: BaseQuantityModel | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.base_quantity, BaseQuantityModel):
            raise TypeError("base_quantity must be a BaseQuantityModel")
        object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        if self.fallback_quantity is not None and not isinstance(self.fallback_quantity, BaseQuantityModel):
            raise TypeError("fallback_quantity must be a BaseQuantityModel or None")

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.CONTINGENT

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        triggered: Any = None
        if inputs is not None and self.condition_id in inputs:
            triggered = inputs[self.condition_id]
        elif context is not None and self.condition_id in context.quantity_overrides:
            triggered = context.quantity_overrides[self.condition_id]
        if not isinstance(triggered, bool):
            raise UnresolvedInstrumentQuantityError(
                f"Unresolved ContingentQuantity: boolean condition {self.condition_id!r} not supplied "
                f"(unresolved quantities are never silently treated as zero)"
            )
        if triggered:
            res = self.base_quantity.resolve(
                context=context,
                delivery_period=delivery_period,
                inputs=inputs,
                formula_registry=formula_registry,
            )
            self._check_bounds(res.amount)
            return replace(res, model=self.quantity_model)
        if self.fallback_quantity is not None:
            res = self.fallback_quantity.resolve(
                context=context,
                delivery_period=delivery_period,
                inputs=inputs,
                formula_registry=formula_registry,
            )
            self._check_bounds(res.amount)
            return replace(res, model=self.quantity_model)
        # Explicitly triggered=False with no fallback means contractual obligation does not activate
        return ResolvedQuantity(
            amount=Decimal("0"),
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
            metadata={"condition_id": self.condition_id, "triggered": False},
        )


@dataclass(frozen=True, kw_only=True)
class ScheduledQuantity(BaseQuantityModel):
    """Amortising, accreting, or custom dated quantity schedule."""

    schedule: tuple[QuantityScheduleEntry, ...]
    schedule_kind: Literal["amortising", "accreting", "custom"] = "amortising"

    def __post_init__(self) -> None:
        super().__post_init__()
        entries = tuple(sorted(self.schedule, key=lambda e: e.effective_date))
        if not entries:
            raise InvalidInstrumentQuantityError("ScheduledQuantity requires at least one QuantityScheduleEntry")
        if any(not isinstance(e, QuantityScheduleEntry) for e in entries):
            raise TypeError("schedule must contain QuantityScheduleEntry instances")
        dates = [e.effective_date for e in entries]
        if len(set(dates)) != len(dates):
            raise InvalidInstrumentQuantityError("Duplicate effective_date values in ScheduledQuantity")
        if self.schedule_kind == "amortising":
            for prev, nxt in zip(entries, entries[1:]):
                if nxt.quantity > prev.quantity:
                    raise InvalidInstrumentQuantityError("Amortising schedule quantities must be non-increasing over time")
        elif self.schedule_kind == "accreting":
            for prev, nxt in zip(entries, entries[1:]):
                if nxt.quantity < prev.quantity:
                    raise InvalidInstrumentQuantityError("Accreting schedule quantities must be non-decreasing over time")
        elif self.schedule_kind != "custom":
            raise InvalidInstrumentQuantityError(f"Unsupported schedule_kind {self.schedule_kind!r}")
        object.__setattr__(self, "schedule", entries)

    @property
    def quantity_model(self) -> QuantityModel:
        if self.schedule_kind == "amortising":
            return QuantityModel.AMORTISING
        if self.schedule_kind == "accreting":
            return QuantityModel.ACCRETING
        return QuantityModel.PROFILED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        eff: date | None = None
        if inputs is not None and "effective_date" in inputs:
            eff = _coerce_date(inputs["effective_date"], "effective_date")
        elif context is not None and context.effective_date is not None:
            eff = context.effective_date
        if eff is None:
            raise UnresolvedInstrumentQuantityError("ScheduledQuantity requires an explicit effective_date to resolve active quantity")
        active: QuantityScheduleEntry | None = None
        for entry in self.schedule:
            if entry.effective_date <= eff:
                active = entry
            else:
                break
        if active is None:
            raise UnresolvedInstrumentQuantityError(f"No scheduled quantity active on {eff.isoformat()}")
        self._check_bounds(active.quantity)
        return ResolvedQuantity(
            amount=active.quantity,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.SCHEDULED,
            commodity_id=self.commodity_id,
            metadata={"effective_date": eff.isoformat(), "schedule_entry_date": active.effective_date.isoformat()},
        )


@dataclass(frozen=True, kw_only=True)
class UnlimitedQuantity(BaseQuantityModel):
    """Explicitly open/unlimited contractual quantity (only where contract leaves quantity open)."""

    explicitly_open: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.explicitly_open is not True:
            raise InvalidInstrumentQuantityError("UnlimitedQuantity must explicitly declare explicitly_open=True")

    @property
    def quantity_model(self) -> QuantityModel:
        return QuantityModel.UNLIMITED

    def resolve(self, *, context=None, delivery_period=None, inputs=None, formula_registry=None) -> ResolvedQuantity:
        raw: Any = None
        if inputs is not None and "quantity" in inputs:
            raw = inputs["quantity"]
        elif context is not None and "quantity" in context.quantity_overrides:
            raw = context.quantity_overrides["quantity"]
        if raw is None:
            raise InvalidInstrumentQuantityError(
                "UnlimitedQuantity is contractually open and requires an explicit supplied quantity to resolve"
            )
        amt = _coerce_decimal(raw, "quantity")
        assert amt is not None
        self._check_bounds(amt)
        return ResolvedQuantity(
            amount=amt,
            unit=self.unit,
            model=self.quantity_model,
            state=QuantityState.NOMINAL,
            commodity_id=self.commodity_id,
        )


QuantityTarget = BaseQuantityModel | InstrumentQuantity | QuantityTerms | BaseInstrument


def _unwrap_quantity(target: QuantityTarget) -> BaseQuantityModel | InstrumentQuantity | QuantityTerms:
    if isinstance(target, BaseInstrument):
        terms = target.get_terms()
        if isinstance(terms.quantity, (BaseQuantityModel, QuantityTerms)):
            return terms.quantity
        if terms.quantity_definition is not None:
            return terms.quantity_definition
        raise UnresolvedInstrumentQuantityError(f"Instrument {target.instrument_id!r} defines no quantity model or quantity_definition")
    if isinstance(target, (BaseQuantityModel, InstrumentQuantity, QuantityTerms)):
        return target
    raise TypeError(f"Unsupported quantity target type {type(target).__name__}")


# ---------------------------------------------------------------------------
# Section 15.6 — All 12 required public functions
# ---------------------------------------------------------------------------


def get_quantity_type(target: QuantityTarget) -> QuantityModel:
    """Return the :class:`QuantityModel` describing ``target``."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, BaseQuantityModel):
        return obj.quantity_model
    if isinstance(obj, QuantityTerms):
        if obj.quantity_type is not None:
            return QuantityModel(obj.quantity_type.value)
        return QuantityModel.FIXED
    # InstrumentQuantity
    if obj.basis:
        b = obj.basis.lower()
        for m in QuantityModel:
            if m.value in b:
                return m
    if obj.multiplier is not None and obj.quantity is None:
        return QuantityModel.INDEX_MULTIPLIER
    return QuantityModel.FIXED


def get_nominal_quantity(target: QuantityTarget) -> ResolvedQuantity | None:
    """Return the nominal contractual quantity if statically defined, or ``None`` if variable/unspecified."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, FixedQuantity):
        return obj.resolve()
    if isinstance(obj, EntitlementQuantity):
        return obj.resolve()
    if isinstance(obj, IndexMultiplierQuantity):
        return obj.resolve()
    if isinstance(obj, VariableQuantity):
        if obj.nominal_quantity is None:
            return None
        return ResolvedQuantity(amount=obj.nominal_quantity, unit=obj.unit, model=obj.quantity_model, state=QuantityState.NOMINAL, commodity_id=obj.commodity_id)
    if isinstance(obj, (NominatedQuantity, MeteredQuantity)):
        if obj.contracted_quantity is None:
            return None
        return ResolvedQuantity(amount=obj.contracted_quantity, unit=obj.unit, model=obj.quantity_model, state=QuantityState.NOMINAL, commodity_id=obj.commodity_id)
    if isinstance(obj, ScheduledQuantity):
        return ResolvedQuantity(amount=obj.schedule[0].quantity, unit=obj.unit, model=obj.quantity_model, state=QuantityState.NOMINAL, commodity_id=obj.commodity_id)
    if isinstance(obj, RateQuantity):
        try:
            return obj.resolve()
        except ValueError:
            return None
    if isinstance(obj, ProfiledQuantity):
        try:
            return obj.resolve()
        except ValueError:
            return None
    if isinstance(obj, InstrumentQuantity):
        if obj.quantity is None:
            return None
        return ResolvedQuantity(amount=obj.quantity, unit=obj.unit or "", model=get_quantity_type(obj), state=QuantityState.NOMINAL, commodity_id=obj.commodity_id)
    if isinstance(obj, QuantityTerms):
        if obj.quantity is None or obj.unit is None:
            return None
        return ResolvedQuantity(amount=obj.quantity, unit=obj.unit, model=get_quantity_type(obj), state=QuantityState.NOMINAL)
    return None


def get_minimum_quantity(target: QuantityTarget) -> ResolvedQuantity | None:
    """Return the explicit contractual lower quantity bound, or ``None`` if unbounded."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, BaseQuantityModel) and obj.minimum_quantity is not None:
        return ResolvedQuantity(amount=obj.minimum_quantity, unit=obj.unit, model=obj.quantity_model, state=QuantityState.MINIMUM, commodity_id=obj.commodity_id)
    if isinstance(obj, QuantityTerms) and obj.quantity is not None and obj.tolerance_lower is not None and obj.unit is not None:
        lo = obj.quantity - _mul_exact(obj.quantity, obj.tolerance_lower)
        return ResolvedQuantity(amount=lo, unit=obj.unit, model=get_quantity_type(obj), state=QuantityState.MINIMUM)
    return None


def get_maximum_quantity(target: QuantityTarget) -> ResolvedQuantity | None:
    """Return the explicit contractual upper quantity bound, or ``None`` if unbounded."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, BaseQuantityModel) and obj.maximum_quantity is not None:
        return ResolvedQuantity(amount=obj.maximum_quantity, unit=obj.unit, model=obj.quantity_model, state=QuantityState.MAXIMUM, commodity_id=obj.commodity_id)
    if isinstance(obj, QuantityTerms) and obj.quantity is not None and obj.tolerance_upper is not None and obj.unit is not None:
        hi = obj.quantity + _mul_exact(obj.quantity, obj.tolerance_upper)
        return ResolvedQuantity(amount=hi, unit=obj.unit, model=get_quantity_type(obj), state=QuantityState.MAXIMUM)
    return None


@_chain_errors(InvalidInstrumentQuantityError)
def resolve_contract_quantity(
    target: QuantityTarget,
    *,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> ResolvedQuantity:
    """Resolve contractual quantity explicitly; raises ``ValueError`` if unresolved (never returns 0 silently)."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, BaseQuantityModel):
        return obj.resolve(context=context, inputs=inputs, formula_registry=formula_registry)
    if isinstance(obj, InstrumentQuantity):
        if obj.quantity is None:
            raise UnresolvedInstrumentQuantityError("Unresolved InstrumentQuantity: quantity amount is None")
        amt = _mul_exact(obj.quantity, obj.multiplier) if obj.multiplier is not None else obj.quantity
        return ResolvedQuantity(amount=amt, unit=obj.unit or "", model=get_quantity_type(obj), state=QuantityState.NOMINAL, commodity_id=obj.commodity_id)
    if isinstance(obj, QuantityTerms):
        if obj.quantity is None or obj.unit is None:
            raise UnresolvedInstrumentQuantityError("Unresolved QuantityTerms: quantity and unit are required")
        amt = _mul_exact(obj.quantity, obj.multiplier) if obj.multiplier is not None else obj.quantity
        return ResolvedQuantity(amount=amt, unit=obj.unit, model=get_quantity_type(obj), state=QuantityState.NOMINAL)
    raise TypeError(f"Unsupported quantity target {type(target).__name__}")


def resolve_delivery_quantity(
    target: QuantityTarget,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentQuantityContext | None = None,
    inputs: Mapping[str, Any] | None = None,
    formula_registry: Mapping[str, Callable[..., Decimal]] | None = None,
) -> ResolvedQuantity:
    """Resolve physical delivery quantity over an explicit Core Calendar ``DeliveryPeriod``."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, BaseQuantityModel):
        return obj.resolve(
            context=context,
            delivery_period=delivery_period,
            inputs=inputs,
            formula_registry=formula_registry,
        )
    return resolve_contract_quantity(obj, context=context, inputs=inputs, formula_registry=formula_registry)


def scale_quantity(
    target: BaseQuantityModel | InstrumentQuantity | ResolvedQuantity,
    factor: Decimal | Fraction | int | str,
) -> Any:
    """Return a new immutable quantity object scaled by exact positive ``factor``."""
    f = _coerce_ratio(factor, "factor")
    if f is None or f <= 0:
        raise InvalidInstrumentQuantityError("Scale factor must be strictly positive")

    if isinstance(target, ResolvedQuantity):
        return ResolvedQuantity(
            amount=_mul_exact(target.amount, f),
            unit=target.unit,
            model=target.model,
            state=target.state,
            commodity_id=target.commodity_id,
            component_breakdown=tuple((cid, _mul_exact(amt, f), u) for cid, amt, u in target.component_breakdown),
            metadata=dict(target.metadata),
        )
    if isinstance(target, FixedQuantity):
        return replace(target, lot_count=_mul_ratio(target.lot_count, f))
    if isinstance(target, RateQuantity):
        return replace(target, contract_count=_mul_ratio(target.contract_count, f))
    if isinstance(target, ProfiledQuantity):
        return replace(
            target,
            slices=tuple(replace(s, rate=_mul_exact(s.rate, f)) for s in target.slices),
        )
    if isinstance(target, IndexMultiplierQuantity):
        return replace(target, contract_count=_mul_ratio(target.contract_count, f))
    if isinstance(target, EntitlementQuantity):
        return replace(target, count=_mul_exact(target.count, f))
    if isinstance(target, ScheduledQuantity):
        return replace(
            target,
            schedule=tuple(replace(e, quantity=_mul_exact(e.quantity, f)) for e in target.schedule),
        )
    if isinstance(target, CompositeQuantity):
        return replace(
            target,
            components=tuple((cid, m, _mul_ratio(w, f)) for cid, m, w in target.components),
        )
    if isinstance(target, InstrumentQuantity):
        if target.quantity is None:
            raise UnresolvedInstrumentQuantityError("Cannot scale an InstrumentQuantity whose quantity is None")
        return InstrumentQuantity(
            quantity=_mul_exact(target.quantity, f),
            unit=target.unit,
            basis=target.basis,
            multiplier=target.multiplier,
            lot_size=target.lot_size,
            commodity_id=target.commodity_id,
            parameters=dict(target.parameters),
        )
    raise TypeError(f"Cannot scale quantity of type {type(target).__name__}")


@_chain_errors(InvalidInstrumentQuantityError)
def convert_quantity(
    target: ResolvedQuantity | InstrumentQuantity | PhysicalQuantity,
    target_unit: str,
    **conversion_options: Any,
) -> ResolvedQuantity:
    """Convert a resolved/physical quantity to ``target_unit`` via Core Units."""
    dest = _text(target_unit, "target_unit")
    if isinstance(target, PhysicalQuantity):
        pq = target
        model = QuantityModel.FIXED
        state = QuantityState.NOMINAL
        comm = CommodityId(pq.commodity_id) if pq.commodity_id else None
    elif isinstance(target, ResolvedQuantity):
        pq = target.physical_quantity or PhysicalQuantity(
            target.amount,
            target.unit,
            commodity_id=str(target.commodity_id) if target.commodity_id else None,
        )
        model = target.model
        state = target.state
        comm = target.commodity_id
    elif isinstance(target, InstrumentQuantity):
        if target.quantity is None or target.unit is None:
            raise UnresolvedInstrumentQuantityError("Cannot convert unresolved InstrumentQuantity")
        pq = target.physical_quantity or PhysicalQuantity(
            target.quantity,
            target.unit,
            commodity_id=str(target.commodity_id) if target.commodity_id else None,
        )
        model = get_quantity_type(target)
        state = QuantityState.NOMINAL
        comm = target.commodity_id
    else:
        raise TypeError(f"Unsupported type for convert_quantity: {type(target).__name__}")

    if conversion_options:
        converted = _core_convert(pq, dest, **conversion_options)
        out_qty = converted.quantity if hasattr(converted, "quantity") else converted
    else:
        out_qty = pq.to(dest).quantity

    mag = out_qty.magnitude
    dec_amt = mag if isinstance(mag, Decimal) else Decimal(str(mag))
    return ResolvedQuantity(
        amount=dec_amt,
        unit=dest,
        model=model,
        state=state,
        commodity_id=comm,
    )


def get_quantity_profile(
    target: QuantityTarget,
    *,
    delivery_period: DeliveryPeriod | None = None,
    context: InstrumentQuantityContext | None = None,
) -> tuple[QuantityProfileSlice, ...]:
    """Return the time-ordered :class:`QuantityProfileSlice` schedule for ``target``."""
    obj = _unwrap_quantity(target)
    if isinstance(obj, ProfiledQuantity):
        return obj.slices
    if isinstance(obj, RateQuantity):
        eff_period = delivery_period or obj.delivery_period
        eff_start = (
            context.delivery_period_start
            if (context is not None and context.delivery_period_start is not None)
            else (eff_period.interval.start if eff_period is not None else obj.delivery_start)
        )
        from datetime import timedelta

        eff_end = (
            context.delivery_period_end
            if (context is not None and context.delivery_period_end is not None)
            else ((eff_period.interval.end - timedelta(days=1)) if eff_period is not None else obj.delivery_end)
        )
        return (
            QuantityProfileSlice(
                start_date=eff_start,
                end_date=eff_end,
                rate=obj.contractual_rate,
                duration=obj.duration_override,
                rate_unit=obj.rate_unit,
                duration_unit=obj.duration_unit,
                output_unit=obj.unit,
                timezone=eff_period.timezone if eff_period is not None else obj.timezone,
                label="rate_based_period",
            ),
        )
    if isinstance(obj, ScheduledQuantity):
        return tuple(
            QuantityProfileSlice(
                start_date=e.effective_date,
                rate=e.quantity,
                duration=Decimal("1"),
                rate_unit=obj.unit,
                duration_unit="period",
                output_unit=obj.unit,
                label=f"schedule:{e.effective_date.isoformat()}",
            )
            for e in obj.schedule
        )
    return ()


def get_quantity_requirements(target: QuantityTarget) -> tuple[QuantityRequirement, ...]:
    """Return all external/calendar/input requirements needed to resolve ``target``."""
    obj = _unwrap_quantity(target)
    reqs: list[QuantityRequirement] = []
    if isinstance(obj, RateQuantity) and obj.delivery_period is None and obj.duration_override is None and (
        obj.delivery_start is None or obj.delivery_end is None
    ):
        reqs.append(
            QuantityRequirement(
                requirement_id="qty.delivery_period",
                requirement_type="delivery_period",
                state=QuantityState.SCHEDULED,
                description=f"Delivery period required to count {obj.duration_unit}s for RateQuantity",
            )
        )
    elif isinstance(obj, VariableQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id=f"qty.input.{obj.input_key}",
                requirement_type="contractual_input",
                state=QuantityState.NOMINAL,
                description=f"Explicit value required for {obj.input_key!r}",
            )
        )
    elif isinstance(obj, NominatedQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id=f"qty.nomination.{obj.input_key}",
                requirement_type="nomination",
                state=QuantityState.NOMINATED,
                description=f"External nomination required for {obj.input_key!r}",
            )
        )
    elif isinstance(obj, MeteredQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id=f"qty.meter.{obj.input_key}",
                requirement_type="meter_observation",
                state=QuantityState.METERED,
                description=f"Physical meter observation required for {obj.input_key!r}",
            )
        )
    elif isinstance(obj, FormulaQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id=f"qty.formula.{obj.formula_id}",
                requirement_type="registered_formula",
                state=QuantityState.NOMINAL,
                description=f"Registered formula {obj.formula_id!r} required",
            )
        )
        for inp in obj.required_inputs:
            reqs.append(
                QuantityRequirement(
                    requirement_id=f"qty.formula_input.{inp}",
                    requirement_type="formula_input",
                    state=QuantityState.NOMINAL,
                    description=f"Formula input {inp!r} required",
                )
            )
    elif isinstance(obj, ContingentQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id=f"qty.condition.{obj.condition_id}",
                requirement_type="contractual_condition",
                state=QuantityState.NOMINAL,
                description=f"Boolean evaluation of condition {obj.condition_id!r} required",
            )
        )
        reqs.extend(get_quantity_requirements(obj.base_quantity))
    elif isinstance(obj, ScheduledQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id="qty.effective_date",
                requirement_type="effective_date",
                state=QuantityState.SCHEDULED,
                description="Explicit effective_date required to select active scheduled quantity",
            )
        )
    elif isinstance(obj, CompositeQuantity):
        for _, comp_model, _ in obj.components:
            reqs.extend(get_quantity_requirements(comp_model))
    elif isinstance(obj, UnlimitedQuantity):
        reqs.append(
            QuantityRequirement(
                requirement_id="qty.open_quantity",
                requirement_type="supplied_quantity",
                state=QuantityState.NOMINAL,
                description="Open/unlimited contract requires an explicit supplied quantity",
            )
        )
    return tuple(reqs)


def validate_quantity(target: QuantityTarget) -> InstrumentValidationResult:
    """Validate structural coherence and contractual bounds of a quantity model."""
    obj = _unwrap_quantity(target)
    issues: list[InstrumentValidationIssue] = []

    if isinstance(obj, BaseQuantityModel):
        nom = get_nominal_quantity(obj)
        if nom is not None:
            if obj.minimum_quantity is not None and nom.amount < obj.minimum_quantity:
                issues.append(
                    InstrumentValidationIssue(
                        code="QTY_BELOW_MINIMUM",
                        severity=ValidationSeverity.ERROR,
                        message=f"Nominal quantity {nom.amount} is below minimum_quantity {obj.minimum_quantity}",
                        field_path="minimum_quantity",
                    )
                )
            if obj.maximum_quantity is not None and nom.amount > obj.maximum_quantity:
                issues.append(
                    InstrumentValidationIssue(
                        code="QTY_ABOVE_MAXIMUM",
                        severity=ValidationSeverity.ERROR,
                        message=f"Nominal quantity {nom.amount} exceeds maximum_quantity {obj.maximum_quantity}",
                        field_path="maximum_quantity",
                    )
                )
        if isinstance(obj, ProfiledQuantity):
            for idx, s in enumerate(obj.slices):
                if s.output_unit.lower() != obj.unit.lower():
                    issues.append(
                        InstrumentValidationIssue(
                            code="QTY_SLICE_UNIT_MISMATCH",
                            severity=ValidationSeverity.ERROR,
                            message=f"Profile slice {idx} unit {s.output_unit!r} mismatches {obj.unit!r}",
                            field_path=f"slices[{idx}].output_unit",
                        )
                    )
        if isinstance(obj, CompositeQuantity):
            for cid, comp_model, _ in obj.components:
                issues.extend(validate_quantity(comp_model).issues)
                dim_res = validate_quantity_dimensions(comp_model, obj.unit)
                if not dim_res.is_valid:
                    issues.append(
                        InstrumentValidationIssue(
                            code="QTY_COMPONENT_DIMENSION_MISMATCH",
                            severity=ValidationSeverity.WARNING,
                            message=f"Component {cid!r} unit {comp_model.unit!r} is not directly convertible to {obj.unit!r}",
                            field_path=f"components.{cid}",
                        )
                    )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))


def validate_quantity_dimensions(
    target: QuantityTarget | ResolvedQuantity | PhysicalQuantity,
    expected_unit: str,
) -> InstrumentValidationResult:
    """Validate via Core Units that ``target``'s unit has the same dimensionality as ``expected_unit``."""
    exp_str = _text(expected_unit, "expected_unit")
    if isinstance(target, PhysicalQuantity):
        actual_unit_str = str(target.units)
    elif isinstance(target, ResolvedQuantity):
        actual_unit_str = target.unit
    else:
        obj = _unwrap_quantity(target)
        actual_unit_str = obj.unit or ""

    issues: list[InstrumentValidationIssue] = []
    try:
        u_actual = parse_unit(actual_unit_str)
        u_expected = parse_unit(exp_str)
    except Exception as exc:
        issues.append(
            InstrumentValidationIssue(
                code="QTY_UNKNOWN_UNIT",
                cause=exc,
                severity=ValidationSeverity.ERROR,
                message=f"Could not parse unit for dimensional validation ({actual_unit_str!r} vs {exp_str!r}): {exc}",
                field_path="unit",
            )
        )
    else:
        if u_actual.dimensionality != u_expected.dimensionality:
            issues.append(
                InstrumentValidationIssue(
                    code="QTY_INCOMPATIBLE_DIMENSIONS",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Unit {actual_unit_str!r} ({u_actual.dimensionality}) is dimensionally "
                        f"incompatible with expected unit {exp_str!r} ({u_expected.dimensionality})"
                    ),
                    field_path="unit",
                )
            )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(is_valid=not has_errors, issues=tuple(issues))

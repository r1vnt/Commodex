"""Shared base abstractions, direction/scaling/bounds/rounding helpers for linear payoffs (Section 7)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ....core.conventions.enums import RoundingMode
from ...specifications.identifiers import _text
from ..base import LinearPayoff, PayoffCapability
from ..enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from ..primitives.dimensional import convert_dimensional_value, validate_unit_string
from ..primitives.rounding import round_value
from ..primitives.types import DimensionalValue, _exact_decimal
from ..types import PayoffDependency, PayoffResult

__all__ = (
    "LinearDirection",
    "QuotationScale",
    "CapFloorBounds",
    "RoundingConfig",
    "QuantityTier",
    "LinearPeriodSpec",
    "BaseLinearPayoff",
    "validate_contract_multiplier",
    "resolve_linear_input",
    "apply_quotation_scale",
    "apply_quantity_tiers",
    "apply_cap_floor",
    "apply_rounding",
    "build_linear_result",
)


class LinearDirection(StrEnum):
    """Explicit contractual leg direction (signed perspective without storing negative magnitudes)."""

    LONG = "long"
    SHORT = "short"
    RECEIVE = "receive"
    PAY = "pay"

    @property
    def sign(self) -> Decimal:
        if self in (LinearDirection.LONG, LinearDirection.RECEIVE):
            return Decimal("1")
        return Decimal("-1")


def _normalize_ccy(code: str, name: str = "currency") -> str:
    c = _text(code, name).upper()
    if len(c) != 3 or not c.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {c!r})")
    validate_unit_string(c)
    return c


def _opt_ccy(code: str | None, name: str = "currency") -> str | None:
    return None if code is None else _normalize_ccy(code, name)


def validate_contract_multiplier(value: Decimal | int | str, name: str = "contract_multiplier") -> Decimal:
    """Validate that a contractual multiplier / lot size is strictly positive and finite."""
    dec = _exact_decimal(value, name)
    if dec <= Decimal("0"):
        raise ValueError(f"{name} must be strictly positive (got {dec})")
    return dec


@dataclass(frozen=True, slots=True)
class QuotationScale:
    """Explicit commodity quotation scaling (e.g. USc/bu -> USD/bu via factor=0.01, or unit conversion)."""

    factor: Decimal = Decimal("1")
    source_unit: str | None = None
    target_unit: str | None = None

    def __post_init__(self) -> None:
        f = _exact_decimal(self.factor, "QuotationScale.factor")
        if f <= Decimal("0"):
            raise ValueError(f"QuotationScale.factor must be strictly positive (got {f})")
        object.__setattr__(self, "factor", f)
        if self.source_unit is not None:
            u = _text(self.source_unit, "source_unit")
            validate_unit_string(u)
            object.__setattr__(self, "source_unit", u)
        if self.target_unit is not None:
            u = _text(self.target_unit, "target_unit")
            validate_unit_string(u)
            object.__setattr__(self, "target_unit", u)


@dataclass(frozen=True, slots=True)
class CapFloorBounds:
    """Contractual cap and/or floor applied at either the per-unit price level or aggregate payoff level."""

    cap: Decimal | None = None
    floor: Decimal | None = None
    apply_to: str = "price"  # "price" or "payoff"

    def __post_init__(self) -> None:
        c = _exact_decimal(self.cap, "cap") if self.cap is not None else None
        fl = _exact_decimal(self.floor, "floor") if self.floor is not None else None
        if c is not None and fl is not None and fl > c:
            raise ValueError(f"CapFloorBounds floor ({fl}) cannot exceed cap ({c})")
        if self.apply_to not in ("price", "payoff"):
            raise ValueError(f"CapFloorBounds.apply_to must be 'price' or 'payoff' (got {self.apply_to!r})")
        object.__setattr__(self, "cap", c)
        object.__setattr__(self, "floor", fl)


@dataclass(frozen=True, slots=True)
class RoundingConfig:
    """Explicit contractual rounding stage reusing Core Conventions :class:`RoundingMode`."""

    decimals: int
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN

    def __post_init__(self) -> None:
        if isinstance(self.decimals, bool) or not isinstance(self.decimals, int):
            raise TypeError("RoundingConfig.decimals must be an int")
        if self.decimals < -12 or self.decimals > 28:
            raise ValueError(f"RoundingConfig.decimals must be between -12 and 28 (got {self.decimals})")
        mode = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(self.rounding_mode)
        )
        object.__setattr__(self, "rounding_mode", mode)


@dataclass(frozen=True, slots=True)
class QuantityTier:
    """Quantity-dependent pricing tier applied when total volume falls in ``[min_quantity, max_quantity]``."""

    min_quantity: Decimal
    max_quantity: Decimal | None = None
    price_adjustment: Decimal = Decimal("0")
    override_price: Decimal | None = None

    def __post_init__(self) -> None:
        mn = _exact_decimal(self.min_quantity, "min_quantity")
        if mn < Decimal("0"):
            raise ValueError(f"min_quantity must be >= 0 (got {mn})")
        mx = _exact_decimal(self.max_quantity, "max_quantity") if self.max_quantity is not None else None
        if mx is not None and mx < mn:
            raise ValueError(f"max_quantity ({mx}) cannot be less than min_quantity ({mn})")
        adj = _exact_decimal(self.price_adjustment, "price_adjustment")
        ov = _exact_decimal(self.override_price, "override_price") if self.override_price is not None else None
        object.__setattr__(self, "min_quantity", mn)
        object.__setattr__(self, "max_quantity", mx)
        object.__setattr__(self, "price_adjustment", adj)
        object.__setattr__(self, "override_price", ov)

    def matches(self, qty: Decimal) -> bool:
        if qty < self.min_quantity:
            return False
        if self.max_quantity is not None and qty > self.max_quantity:
            return False
        return True


@dataclass(frozen=True, slots=True)
class LinearPeriodSpec:
    """Contractual specification of a single settlement period inside a multi-period linear swap."""

    period_id: str
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    fixed_price: Decimal | None = None
    fixed_price_reference: str | None = None
    reference_key: str | None = None
    secondary_reference_key: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"LinearPeriodSpec.quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("LinearPeriodSpec requires either quantity or quantity_reference")
        fp = _exact_decimal(self.fixed_price, "fixed_price") if self.fixed_price is not None else None
        object.__setattr__(self, "fixed_price", fp)
        if self.fixed_price_reference is not None:
            object.__setattr__(self, "fixed_price_reference", _text(self.fixed_price_reference, "fixed_price_reference"))
        if self.reference_key is not None:
            object.__setattr__(self, "reference_key", _text(self.reference_key, "reference_key"))
        if self.secondary_reference_key is not None:
            object.__setattr__(self, "secondary_reference_key", _text(self.secondary_reference_key, "secondary_reference_key"))
        if self.start_date is not None and self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("LinearPeriodSpec.end_date cannot precede start_date")
        object.__setattr__(self, "weight", _exact_decimal(self.weight, "weight"))


def _extract_mode(context: Any) -> EvaluationMode:
    if context is not None and hasattr(context, "evaluation_mode"):
        mode = context.evaluation_mode
        if isinstance(mode, EvaluationMode):
            return mode
    return EvaluationMode.REALISED


def _to_decimal_value(raw: Any, name: str, *, expected_unit: str | None = None) -> Decimal:
    if isinstance(raw, DimensionalValue):
        dv = convert_dimensional_value(raw, expected_unit) if expected_unit and raw.unit != expected_unit else raw
        return dv.value
    if hasattr(raw, "value") and hasattr(raw, "unit") and not isinstance(raw, (Decimal, int, str)):
        dv = DimensionalValue(_exact_decimal(raw.value, name), unit=raw.unit or "1")
        if expected_unit and dv.unit != expected_unit:
            dv = convert_dimensional_value(dv, expected_unit)
        return dv.value
    return _exact_decimal(raw, name)


def resolve_linear_input(
    context: Any,
    key: str | None,
    *,
    static_value: Decimal | None = None,
    expected_unit: str | None = None,
    is_parameter: bool = False,
) -> tuple[Decimal | None, bool]:
    """Resolve an observation or contractual parameter from ``context`` (never coercing missing inputs to zero)."""
    if static_value is not None:
        return static_value, True
    if key is None or context is None:
        return None, False

    mode = _extract_mode(context)
    if mode is EvaluationMode.SYMBOLIC:
        return None, False

    if isinstance(context, Mapping):
        if key in context and context[key] is not None:
            return _to_decimal_value(context[key], key, expected_unit=expected_unit), True
        return None, False

    # PayoffContext resolution
    if is_parameter:
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            val = params.get(key, None)
            if val is not None:
                return _to_decimal_value(val, key, expected_unit=expected_unit), True
        if hasattr(context, "get_observation_value"):
            val, ok, _ = context.get_observation_value(key)
            if ok:
                return _to_decimal_value(val, key, expected_unit=expected_unit), True
    else:
        if hasattr(context, "get_observation_value"):
            val, ok, _ = context.get_observation_value(key)
            if ok:
                return _to_decimal_value(val, key, expected_unit=expected_unit), True
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            val = params.get(key, None)
            if val is not None:
                return _to_decimal_value(val, key, expected_unit=expected_unit), True
    return None, False


def apply_quotation_scale(value: Decimal, scale: QuotationScale | None) -> Decimal:
    """Apply explicit quotation scaling factor and/or Core Units conversion."""
    if scale is None:
        return value
    scaled = value * scale.factor
    if scale.source_unit and scale.target_unit and scale.source_unit != scale.target_unit:
        dv = convert_dimensional_value(DimensionalValue(scaled, scale.source_unit), scale.target_unit)
        return dv.value
    return scaled


def apply_quantity_tiers(base_price: Decimal, quantity: Decimal, tiers: tuple[QuantityTier, ...]) -> Decimal:
    """Apply quantity-dependent pricing adjustments or overrides when a tier matches ``quantity``."""
    for tier in tiers:
        if tier.matches(quantity):
            if tier.override_price is not None:
                return tier.override_price + tier.price_adjustment
            return base_price + tier.price_adjustment
    return base_price


def apply_cap_floor(value: Decimal, bounds: CapFloorBounds | None, *, target: str) -> Decimal:
    """Apply contractual cap and/or floor when ``bounds.apply_to == target``."""
    if bounds is None or bounds.apply_to != target:
        return value
    out = value
    if bounds.cap is not None and out > bounds.cap:
        out = bounds.cap
    if bounds.floor is not None and out < bounds.floor:
        out = bounds.floor
    return out


def apply_rounding(value: Decimal, rounding: RoundingConfig | None, *, unit: str = "1") -> Decimal:
    """Apply explicit contractual rounding reusing Core Conventions :class:`RoundingMode`."""
    if rounding is None:
        return value
    return round_value(
        DimensionalValue(value, unit=unit),
        decimals=rounding.decimals,
        rounding_mode=rounding.rounding_mode,
    ).value


def build_linear_result(
    *,
    payoff_id: str,
    mode: EvaluationMode,
    signed_value: Decimal | None,
    currency: str,
    unit: str | None = None,
    quantity: Decimal | None = None,
    status: EvaluationStatus = EvaluationStatus.COMPLETE,
    component_results: tuple[PayoffResult, ...] = (),
    unresolved: tuple[str, ...] = (),
    diagnostics: tuple[str, ...] = (),
) -> PayoffResult:
    """Construct a standard :class:`PayoffResult` recording both signed and gross outcomes in diagnostics."""
    diag_list = list(diagnostics)
    if signed_value is not None:
        gross = abs(signed_value)
        diag_list.append(f"gross_value={format(gross.normalize(), 'f')}")
    return PayoffResult(
        payoff_id=payoff_id,
        status=status,
        outcome_type=PayoffOutcomeType.CASH,
        mode=mode,
        value=signed_value,
        quantity=quantity,
        currency=currency,
        unit=unit or currency,
        component_results=component_results,
        unresolved_requirements=unresolved,
        diagnostics=tuple(diag_list),
    )


@dataclass(frozen=True, kw_only=True)
class BaseLinearPayoff(LinearPayoff):
    """Common immutable base class for all Commodex linear commodity payoffs (Section 7)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset({PayoffCapability.LINEAR})

    currency: str
    direction: LinearDirection = LinearDirection.LONG
    quotation_scale: QuotationScale | None = None
    cap_floor: CapFloorBounds | None = None
    rounding: RoundingConfig | None = None
    allow_negative_prices: bool = True
    settlement_currency: str | None = None
    fx_reference: str | None = None
    fixed_fx_rate: Decimal | None = None
    quantity_tiers: tuple[QuantityTier, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        direction = (
            self.direction if isinstance(self.direction, LinearDirection) else LinearDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", direction)
        if self.quotation_scale is not None and not isinstance(self.quotation_scale, QuotationScale):
            raise TypeError("quotation_scale must be a QuotationScale or None")
        if self.cap_floor is not None and not isinstance(self.cap_floor, CapFloorBounds):
            raise TypeError("cap_floor must be a CapFloorBounds or None")
        if self.rounding is not None and not isinstance(self.rounding, RoundingConfig):
            raise TypeError("rounding must be a RoundingConfig or None")
        if not isinstance(self.allow_negative_prices, bool):
            raise TypeError("allow_negative_prices must be a bool")
        object.__setattr__(self, "settlement_currency", _opt_ccy(self.settlement_currency, "settlement_currency"))
        if self.fx_reference is not None:
            object.__setattr__(self, "fx_reference", _text(self.fx_reference, "fx_reference"))
        if self.fixed_fx_rate is not None:
            fx = _exact_decimal(self.fixed_fx_rate, "fixed_fx_rate")
            if fx <= Decimal("0"):
                raise ValueError(f"fixed_fx_rate must be strictly positive (got {fx})")
            object.__setattr__(self, "fixed_fx_rate", fx)
        tiers = tuple(self.quantity_tiers)
        for t in tiers:
            if not isinstance(t, QuantityTier):
                raise TypeError("All quantity_tiers entries must be QuantityTier instances")
        object.__setattr__(self, "quantity_tiers", tiers)

    @property
    def output_currency(self) -> str:
        return self.settlement_currency or self.currency

    def _validate_price_sign(self, price: Decimal, label: str) -> None:
        if not self.allow_negative_prices and price < Decimal("0"):
            raise ValueError(f"Negative {label} ({price}) is prohibited when allow_negative_prices=False")

    def _resolve_fx_rate(self, context: Any) -> tuple[Decimal | None, bool]:
        if self.settlement_currency is None or self.settlement_currency == self.currency:
            return Decimal("1"), True
        if self.fixed_fx_rate is not None:
            return self.fixed_fx_rate, True
        if self.fx_reference is None:
            raise ValueError(
                f"settlement_currency ({self.settlement_currency}) differs from currency ({self.currency}) "
                "but neither fx_reference nor fixed_fx_rate was provided"
            )
        val, ok = resolve_linear_input(context, self.fx_reference)
        if ok and val is not None and val <= Decimal("0"):
            raise ValueError(f"FX rate {self.fx_reference!r} must be strictly positive (got {val})")
        return val, ok

    def _finalize_amount(
        self,
        raw_unsigned_or_signed: Decimal,
        context: Any,
        *,
        apply_direction: bool = True,
    ) -> tuple[Decimal | None, tuple[str, ...]]:
        """Apply direction sign, payoff-level cap/floor, FX conversion, and rounding."""
        val = raw_unsigned_or_signed * self.direction.sign if apply_direction else raw_unsigned_or_signed
        val = apply_cap_floor(val, self.cap_floor, target="payoff")
        fx, ok = self._resolve_fx_rate(context)
        if not ok or fx is None:
            return None, (self.fx_reference or "fx_rate",)
        val = val * fx
        val = apply_rounding(val, self.rounding, unit=self.output_currency)
        return val, ()

    def validate(self) -> None:
        super().validate()
        if (
            self.settlement_currency is not None
            and self.settlement_currency != self.currency
            and self.fx_reference is None
            and self.fixed_fx_rate is None
        ):
            raise ValueError(
                f"Payoff {self.payoff_id!r} specifies settlement_currency={self.settlement_currency!r} "
                f"!= currency={self.currency!r} without fx_reference or fixed_fx_rate"
            )

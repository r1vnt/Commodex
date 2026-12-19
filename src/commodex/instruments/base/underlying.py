"""Underlying asset, observable, and selection-mechanism model for Commodex instruments (Section 18).

Supports both tradable underlyings (spot instruments, futures, forwards, swaps,
options, entitlements) and non-tradable reference assets (physical commodities,
commodity grades, commodity-location pairs, benchmarks, indices, spreads,
baskets, weather observations, physical services, interest rates, FX rates, and
custom observables).

Non-tradable underlyings are never forced to possess an ``InstrumentId``.
Prompt-date and rolling contract calculations are delegated to Core Calendar
(``commodex.core.calendar.prompts`` and ``commodex.core.calendar.rolling``) or
an explicitly supplied resolver rather than re-implemented here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Any, Self

from ...core.calendar.prompts.resolution import PromptResolutionContext, resolve_prompt_code
from ...core.calendar.tenors import tenor_to_date_range
from ...core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from ...core.units.registry import parse_unit
from ..specifications.underlying.reference_selection import select_contract
from ..specifications.identifiers import (
    CommodityId,
    InstrumentId,
    ProductId,
    _text,
)
from ..specifications.types import SpecificationReference
from .base import BaseInstrument, CompositeInstrument
from .context import (
    InstrumentContext,
    InstrumentHistoricalContext,
    InstrumentResolutionContext,
    _coerce_date,
    _coerce_decimal,
    _coerce_utc,
    _opt_text,
)
from .contract import InstrumentContract
from .enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
    ValidationSeverity,
)
from .references import (
    BenchmarkReference,
    GradeReference,
    IndexReference,
    LocationReference,
    ProductReference,
)
from .types import (
    CalendarReference,
    InstrumentDependency,
    InstrumentLeg,
    InstrumentReference,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    ObservationReference,
    UnderlyingReference,
    _coerce_ratio,
    _coerce_spec_ref,
    _decode_value,
    _encode_spec_ref,
    _encode_value,
    _freeze_mapping,
)

__all__ = (
    "select_contract",
    # Section 18.1 & 18.2 — Enums & Models
    "UnderlyingType",
    "UnderlyingTradability",
    "UnderlyingSelectionMechanism",
    "UnderlyingSelectionRule",
    "UnderlyingQuantityBasis",
    "UnderlyingSpecification",
    "ResolvedUnderlying",
    "TRADABLE_UNDERLYING_TYPES",
    "NON_TRADABLE_UNDERLYING_TYPES",
    "COMPOSITE_UNDERLYING_TYPES",
    # Section 18.3 — All 9 required public functions
    "get_underlying",
    "get_underlyings",
    "resolve_underlying",
    "resolve_underlying_reference",
    "get_underlying_type",
    "get_underlying_quantity_basis",
    "get_underlying_dependencies",
    "validate_underlying",
    "validate_underlying_compatibility",
)


# ---------------------------------------------------------------------------
# Section 18.1 — Tradability & Underlying Categories
# ---------------------------------------------------------------------------


class UnderlyingTradability(StrEnum):
    """Whether an underlying asset is directly tradable or a non-tradable reference."""

    TRADABLE = "tradable"
    NON_TRADABLE = "non_tradable"
    COMPOSITE = "composite"
    CONDITIONAL = "conditional"


TRADABLE_UNDERLYING_TYPES: frozenset[UnderlyingType] = frozenset(
    {
        UnderlyingType.SPOT,
        UnderlyingType.FUTURE,
        UnderlyingType.FORWARD,
        UnderlyingType.SWAP,
        UnderlyingType.OPTION,
        UnderlyingType.ENTITLEMENT,
        UnderlyingType.FUTURES_PRODUCT,
    }
)

COMPOSITE_UNDERLYING_TYPES: frozenset[UnderlyingType] = frozenset(
    {
        UnderlyingType.SPREAD,
        UnderlyingType.BASKET,
        UnderlyingType.RATIO,
    }
)

NON_TRADABLE_UNDERLYING_TYPES: frozenset[UnderlyingType] = frozenset(
    {
        UnderlyingType.COMMODITY,
        UnderlyingType.GRADE,
        UnderlyingType.COMMODITY_LOCATION,
        UnderlyingType.BENCHMARK,
        UnderlyingType.INDEX,
        UnderlyingType.WEATHER_OBSERVATION,
        UnderlyingType.WEATHER_INDEX,
        UnderlyingType.PHYSICAL_SERVICE,
        UnderlyingType.CAPACITY,
        UnderlyingType.INTEREST_RATE,
        UnderlyingType.FX_RATE,
        UnderlyingType.CUSTOM_OBSERVABLE,
        UnderlyingType.OBSERVATION,
        UnderlyingType.FREIGHT_INDEX,
        UnderlyingType.EXTERNAL,
        UnderlyingType.SPECIFICATION,
    }
)

_PHYSICAL_DELIVERABLE_TYPES: frozenset[UnderlyingType] = frozenset(
    {
        UnderlyingType.COMMODITY,
        UnderlyingType.GRADE,
        UnderlyingType.COMMODITY_LOCATION,
        UnderlyingType.SPOT,
        UnderlyingType.FUTURE,
        UnderlyingType.FORWARD,
        UnderlyingType.PHYSICAL_SERVICE,
        UnderlyingType.CAPACITY,
        UnderlyingType.ENTITLEMENT,
        UnderlyingType.BASKET,
        UnderlyingType.SPREAD,
    }
)

_PURE_FINANCIAL_OBSERVABLE_TYPES: frozenset[UnderlyingType] = frozenset(
    {
        UnderlyingType.INTEREST_RATE,
        UnderlyingType.FX_RATE,
        UnderlyingType.WEATHER_OBSERVATION,
        UnderlyingType.WEATHER_INDEX,
    }
)


def _default_is_tradable(underlying_type: UnderlyingType) -> bool:
    return underlying_type in TRADABLE_UNDERLYING_TYPES


def _coerce_underlying_type(value: UnderlyingType | str) -> UnderlyingType:
    if isinstance(value, UnderlyingType):
        return value
    return UnderlyingType(str(value).strip().lower())


# ---------------------------------------------------------------------------
# Section 18.2 — Underlying Selection Mechanisms
# ---------------------------------------------------------------------------


class UnderlyingSelectionMechanism(StrEnum):
    """All 13 supported mechanisms for selecting or resolving an underlying (Section 18.2)."""

    EXPLICIT_INSTRUMENT = "explicit_instrument"
    EXPLICIT_PRODUCT = "explicit_product"
    FIXED_CONTRACT_MONTH = "fixed_contract_month"
    FIXED_PROMPT_DATE = "fixed_prompt_date"
    RELATIVE_CONTRACT_MONTH = "relative_contract_month"
    FRONT_MONTH = "front_month"
    NTH_ELIGIBLE_MONTH = "nth_eligible_month"
    DELIVERY_MATCHED_INSTRUMENT = "delivery_matched_instrument"
    ROLLING_REFERENCE = "rolling_reference"
    BENCHMARK_REFERENCE = "benchmark_reference"
    COMPOSITE_REFERENCE = "composite_reference"
    CONDITIONAL_REFERENCE = "conditional_reference"
    CUSTOM_SELECTION_RULE = "custom_selection_rule"


def _coerce_mechanism(value: UnderlyingSelectionMechanism | str) -> UnderlyingSelectionMechanism:
    if isinstance(value, UnderlyingSelectionMechanism):
        return value
    return UnderlyingSelectionMechanism(str(value).strip().lower())


@dataclass(frozen=True, slots=True, kw_only=True)
class UnderlyingSelectionRule:
    """Declarative rule governing how an underlying reference resolves to a target asset or contract."""

    mechanism: UnderlyingSelectionMechanism
    instrument_reference: InstrumentReference | None = None
    product_reference: ProductReference | None = None
    contract_month: str | None = None
    prompt_date: date | None = None
    relative_month_offset: int | None = None
    nth_eligible: int | None = None
    delivery_period: DeliveryPeriod | None = None
    roll_schedule_id: str | None = None
    calendar_id: str | None = None
    notation_profile: str | None = None
    benchmark_reference: BenchmarkReference | None = None
    component_underlyings: tuple[UnderlyingSpecification, ...] = ()
    condition_expression: str | None = None
    custom_rule_id: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        mech = _coerce_mechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mech)
        if self.instrument_reference is not None and not isinstance(self.instrument_reference, InstrumentReference):
            raise TypeError("instrument_reference must be an InstrumentReference or None")
        if self.product_reference is not None and not isinstance(self.product_reference, ProductReference):
            raise TypeError("product_reference must be a ProductReference or None")
        object.__setattr__(self, "contract_month", _opt_text(self.contract_month, "contract_month"))
        object.__setattr__(self, "prompt_date", _coerce_date(self.prompt_date, "prompt_date"))
        if self.relative_month_offset is not None:
            if isinstance(self.relative_month_offset, bool) or not isinstance(self.relative_month_offset, int):
                raise TypeError("relative_month_offset must be an int or None")
        if self.nth_eligible is not None:
            if isinstance(self.nth_eligible, bool) or not isinstance(self.nth_eligible, int):
                raise TypeError("nth_eligible must be an int or None")
            if self.nth_eligible < 1:
                raise ValueError("nth_eligible must be >= 1")
        if self.delivery_period is not None and not isinstance(self.delivery_period, DeliveryPeriod):
            raise TypeError("delivery_period must be a Core Calendar DeliveryPeriod or None")
        object.__setattr__(self, "roll_schedule_id", _opt_text(self.roll_schedule_id, "roll_schedule_id"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "notation_profile", _opt_text(self.notation_profile, "notation_profile"))
        if self.benchmark_reference is not None and not isinstance(self.benchmark_reference, BenchmarkReference):
            raise TypeError("benchmark_reference must be a BenchmarkReference or None")
        comps = tuple(self.component_underlyings)
        if any(not isinstance(c, UnderlyingSpecification) for c in comps):
            raise TypeError("component_underlyings must contain UnderlyingSpecification instances")
        object.__setattr__(self, "component_underlyings", comps)
        object.__setattr__(self, "condition_expression", _opt_text(self.condition_expression, "condition_expression"))
        object.__setattr__(self, "custom_rule_id", _opt_text(self.custom_rule_id, "custom_rule_id"))
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "mechanism": self.mechanism.value,
            "instrument_reference": self.instrument_reference.to_dict() if self.instrument_reference is not None else None,
            "product_reference": self.product_reference.to_dict() if self.product_reference is not None else None,
            "contract_month": self.contract_month,
            "prompt_date": self.prompt_date.isoformat() if self.prompt_date is not None else None,
            "relative_month_offset": self.relative_month_offset,
            "nth_eligible": self.nth_eligible,
            "delivery_period": (
                {
                    "start": self.delivery_period.interval.start.isoformat(),
                    "end": self.delivery_period.interval.end.isoformat(),
                    "timezone": str(self.delivery_period.timezone) if self.delivery_period.timezone is not None else None,
                    "tenor_label": self.delivery_period.tenor_label,
                }
                if self.delivery_period is not None
                else None
            ),
            "roll_schedule_id": self.roll_schedule_id,
            "calendar_id": self.calendar_id,
            "notation_profile": self.notation_profile,
            "benchmark_reference": self.benchmark_reference.to_dict() if self.benchmark_reference is not None else None,
            "component_underlyings": [c.to_dict() for c in self.component_underlyings],
            "condition_expression": self.condition_expression,
            "custom_rule_id": self.custom_rule_id,
            "parameters": _encode_value(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        dp_raw = data.get("delivery_period")
        dp: DeliveryPeriod | None = None
        if isinstance(dp_raw, Mapping):
            dp = DeliveryPeriod(
                DateRange(date.fromisoformat(str(dp_raw["start"])), date.fromisoformat(str(dp_raw["end"]))),
                timezone=dp_raw.get("timezone"),
                tenor_label=dp_raw.get("tenor_label"),
            )
        return cls(
            mechanism=UnderlyingSelectionMechanism(str(data["mechanism"])),
            instrument_reference=(
                InstrumentReference.from_dict(data["instrument_reference"])
                if data.get("instrument_reference") is not None
                else None
            ),
            product_reference=(
                ProductReference.from_dict(data["product_reference"])
                if data.get("product_reference") is not None
                else None
            ),
            contract_month=data.get("contract_month"),
            prompt_date=_coerce_date(data.get("prompt_date"), "prompt_date"),
            relative_month_offset=data.get("relative_month_offset"),
            nth_eligible=data.get("nth_eligible"),
            delivery_period=dp,
            roll_schedule_id=data.get("roll_schedule_id"),
            calendar_id=data.get("calendar_id"),
            notation_profile=data.get("notation_profile"),
            benchmark_reference=(
                BenchmarkReference.from_dict(data["benchmark_reference"])
                if data.get("benchmark_reference") is not None
                else None
            ),
            component_underlyings=tuple(
                UnderlyingSpecification.from_dict(c) for c in (data.get("component_underlyings") or ())
            ),
            condition_expression=data.get("condition_expression"),
            custom_rule_id=data.get("custom_rule_id"),
            parameters=_decode_value(data.get("parameters") or {}),
        )


# ---------------------------------------------------------------------------
# Quantity basis & rich UnderlyingSpecification
# ---------------------------------------------------------------------------


def _classify_unit_dimension(unit: str) -> str | None:
    """Classify a registered Core Units string into a canonical physical dimension name."""
    try:
        parsed = parse_unit(unit)
    except Exception:
        return None
    for label, ref_unit in (
        ("energy", "J"),
        ("power", "W"),
        ("mass", "kg"),
        ("volume", "m**3"),
        ("time", "s"),
        ("temperature", "K"),
    ):
        try:
            if parsed.is_compatible_with(parse_unit(ref_unit)):
                return label
        except Exception:
            continue
    return str(parsed.dimensionality)


@dataclass(frozen=True, slots=True, kw_only=True)
class UnderlyingQuantityBasis:
    """Contractual quantity and unit basis associated with an underlying asset or observable."""

    unit: str | None = None
    dimension: str | None = None
    currency: str | None = None
    lot_size: Decimal | None = None
    contract_multiplier: Decimal | None = None
    measurement_basis: str | None = None
    is_tradable: bool = False
    requires_unit_conversion: bool = False
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        unit = _opt_text(self.unit, "unit")
        object.__setattr__(self, "unit", unit)
        dim = _opt_text(self.dimension, "dimension")
        if dim is None and unit is not None:
            dim = _classify_unit_dimension(unit)
        object.__setattr__(self, "dimension", dim)
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        lot = _coerce_decimal(self.lot_size, "lot_size")
        if lot is not None and lot <= 0:
            raise ValueError("lot_size must be positive")
        object.__setattr__(self, "lot_size", lot)
        mult = _coerce_decimal(self.contract_multiplier, "contract_multiplier")
        if mult is not None and mult <= 0:
            raise ValueError("contract_multiplier must be positive")
        object.__setattr__(self, "contract_multiplier", mult)
        object.__setattr__(self, "measurement_basis", _opt_text(self.measurement_basis, "measurement_basis"))
        if not isinstance(self.is_tradable, bool):
            raise TypeError("is_tradable must be a bool")
        if not isinstance(self.requires_unit_conversion, bool):
            raise TypeError("requires_unit_conversion must be a bool")
        object.__setattr__(self, "parameters", _freeze_mapping(self.parameters, "parameters"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "dimension": self.dimension,
            "currency": self.currency,
            "lot_size": _encode_value(self.lot_size),
            "contract_multiplier": _encode_value(self.contract_multiplier),
            "measurement_basis": self.measurement_basis,
            "is_tradable": self.is_tradable,
            "requires_unit_conversion": self.requires_unit_conversion,
            "parameters": _encode_value(self.parameters),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class UnderlyingSpecification:
    """Rich immutable model of a tradable or non-tradable underlying asset/observable (Section 18.1)."""

    underlying_id: str
    underlying_type: UnderlyingType = UnderlyingType.COMMODITY
    is_tradable: bool | None = None
    commodity_id: CommodityId | None = None
    grade_reference: GradeReference | None = None
    location_reference: LocationReference | None = None
    instrument_reference: InstrumentReference | None = None
    product_reference: ProductReference | None = None
    specification_reference: SpecificationReference | None = None
    benchmark_reference: BenchmarkReference | None = None
    index_reference: IndexReference | None = None
    observation_reference: ObservationReference | None = None
    calendar_reference: CalendarReference | None = None
    selection_rule: UnderlyingSelectionRule | None = None
    unit: str | None = None
    currency: str | None = None
    lot_size: Decimal | None = None
    contract_multiplier: Decimal | None = None
    weight: Decimal | Fraction | None = None
    ratio: Decimal | Fraction | None = None
    components: tuple[UnderlyingSpecification, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "underlying_id", _text(self.underlying_id, "underlying_id"))
        ut = _coerce_underlying_type(self.underlying_type)
        object.__setattr__(self, "underlying_type", ut)
        tradable = _default_is_tradable(ut) if self.is_tradable is None else self.is_tradable
        if not isinstance(tradable, bool):
            raise TypeError("is_tradable must be a bool or None")
        object.__setattr__(self, "is_tradable", tradable)
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        if self.grade_reference is not None and not isinstance(self.grade_reference, GradeReference):
            raise TypeError("grade_reference must be a GradeReference or None")
        if self.location_reference is not None and not isinstance(self.location_reference, LocationReference):
            raise TypeError("location_reference must be a LocationReference or None")
        if self.instrument_reference is not None and not isinstance(self.instrument_reference, InstrumentReference):
            raise TypeError("instrument_reference must be an InstrumentReference or None")
        if self.product_reference is not None and not isinstance(self.product_reference, ProductReference):
            raise TypeError("product_reference must be a ProductReference or None")
        if self.specification_reference is not None:
            object.__setattr__(self, "specification_reference", _coerce_spec_ref(self.specification_reference))
        if self.benchmark_reference is not None and not isinstance(self.benchmark_reference, BenchmarkReference):
            raise TypeError("benchmark_reference must be a BenchmarkReference or None")
        if self.index_reference is not None and not isinstance(self.index_reference, IndexReference):
            raise TypeError("index_reference must be an IndexReference or None")
        if self.observation_reference is not None and not isinstance(self.observation_reference, ObservationReference):
            raise TypeError("observation_reference must be an ObservationReference or None")
        if self.calendar_reference is not None and not isinstance(self.calendar_reference, CalendarReference):
            raise TypeError("calendar_reference must be a CalendarReference or None")
        if self.selection_rule is not None and not isinstance(self.selection_rule, UnderlyingSelectionRule):
            raise TypeError("selection_rule must be an UnderlyingSelectionRule or None")
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        cur = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", cur.upper() if cur is not None else None)
        lot = _coerce_decimal(self.lot_size, "lot_size")
        if lot is not None and lot <= 0:
            raise ValueError("lot_size must be positive")
        object.__setattr__(self, "lot_size", lot)
        mult = _coerce_decimal(self.contract_multiplier, "contract_multiplier")
        if mult is not None and mult <= 0:
            raise ValueError("contract_multiplier must be positive")
        object.__setattr__(self, "contract_multiplier", mult)
        object.__setattr__(self, "weight", _coerce_ratio(self.weight, "weight"))
        object.__setattr__(self, "ratio", _coerce_ratio(self.ratio, "ratio"))
        comps = tuple(self.components)
        if any(not isinstance(c, UnderlyingSpecification) for c in comps):
            raise TypeError("components must contain UnderlyingSpecification instances")
        object.__setattr__(self, "components", comps)
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))

    @property
    def tradability(self) -> UnderlyingTradability:
        if self.selection_rule is not None and self.selection_rule.mechanism is UnderlyingSelectionMechanism.CONDITIONAL_REFERENCE:
            return UnderlyingTradability.CONDITIONAL
        if self.underlying_type in COMPOSITE_UNDERLYING_TYPES or bool(self.components):
            return UnderlyingTradability.COMPOSITE
        return UnderlyingTradability.TRADABLE if self.is_tradable else UnderlyingTradability.NON_TRADABLE

    def to_reference(self) -> UnderlyingReference:
        """Convert to a lightweight :class:`UnderlyingReference` preserving key provenance in metadata."""
        meta = dict(self.metadata)
        if self.grade_reference is not None:
            meta["grade_id"] = str(self.grade_reference.grade_id)
        if self.location_reference is not None:
            meta["location_id"] = str(self.location_reference.location_id)
        if self.product_reference is not None:
            meta["product_id"] = str(self.product_reference.product_id)
        if self.index_reference is not None:
            meta["index_id"] = self.index_reference.index_id
        if self.observation_reference is not None:
            meta["observation_id"] = self.observation_reference.observation_id
        if self.calendar_reference is not None:
            meta["calendar_id"] = self.calendar_reference.calendar_id
        if self.selection_rule is not None:
            meta["selection_rule"] = self.selection_rule.to_dict()
        if self.lot_size is not None:
            meta["lot_size"] = str(self.lot_size)
        if self.contract_multiplier is not None:
            meta["contract_multiplier"] = str(self.contract_multiplier)
        if self.ratio is not None:
            meta["ratio"] = str(self.ratio)
        meta["is_tradable"] = bool(self.is_tradable)
        return UnderlyingReference(
            reference_id=self.underlying_id,
            underlying_type=self.underlying_type,
            commodity_id=self.commodity_id,
            specification_reference=self.specification_reference,
            instrument_id=self.instrument_reference.instrument_id if self.instrument_reference is not None else None,
            benchmark_id=self.benchmark_reference.benchmark_id if self.benchmark_reference is not None else None,
            unit=self.unit,
            currency=self.currency,
            weight=self.weight,
            metadata=meta,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "underlying_id": self.underlying_id,
            "underlying_type": self.underlying_type.value,
            "is_tradable": bool(self.is_tradable),
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "grade_reference": self.grade_reference.to_dict() if self.grade_reference is not None else None,
            "location_reference": self.location_reference.to_dict() if self.location_reference is not None else None,
            "instrument_reference": self.instrument_reference.to_dict() if self.instrument_reference is not None else None,
            "product_reference": self.product_reference.to_dict() if self.product_reference is not None else None,
            "specification_reference": (
                _encode_spec_ref(self.specification_reference) if self.specification_reference is not None else None
            ),
            "benchmark_reference": self.benchmark_reference.to_dict() if self.benchmark_reference is not None else None,
            "index_reference": self.index_reference.to_dict() if self.index_reference is not None else None,
            "observation_reference": self.observation_reference.to_dict() if self.observation_reference is not None else None,
            "calendar_reference": self.calendar_reference.to_dict() if self.calendar_reference is not None else None,
            "selection_rule": self.selection_rule.to_dict() if self.selection_rule is not None else None,
            "unit": self.unit,
            "currency": self.currency,
            "lot_size": _encode_value(self.lot_size),
            "contract_multiplier": _encode_value(self.contract_multiplier),
            "weight": _encode_value(self.weight),
            "ratio": _encode_value(self.ratio),
            "components": [c.to_dict() for c in self.components],
            "metadata": _encode_value(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        spec_raw = data.get("specification_reference")
        return cls(
            underlying_id=str(data["underlying_id"]),
            underlying_type=UnderlyingType(str(data.get("underlying_type", "commodity"))),
            is_tradable=data.get("is_tradable"),
            commodity_id=CommodityId(str(data["commodity_id"])) if data.get("commodity_id") is not None else None,
            grade_reference=GradeReference.from_dict(data["grade_reference"]) if data.get("grade_reference") is not None else None,
            location_reference=(
                LocationReference.from_dict(data["location_reference"])
                if data.get("location_reference") is not None
                else None
            ),
            instrument_reference=(
                InstrumentReference.from_dict(data["instrument_reference"])
                if data.get("instrument_reference") is not None
                else None
            ),
            product_reference=(
                ProductReference.from_dict(data["product_reference"])
                if data.get("product_reference") is not None
                else None
            ),
            specification_reference=_coerce_spec_ref(spec_raw) if spec_raw is not None else None,
            benchmark_reference=(
                BenchmarkReference.from_dict(data["benchmark_reference"])
                if data.get("benchmark_reference") is not None
                else None
            ),
            index_reference=IndexReference.from_dict(data["index_reference"]) if data.get("index_reference") is not None else None,
            observation_reference=(
                ObservationReference.from_dict(data["observation_reference"])
                if data.get("observation_reference") is not None
                else None
            ),
            calendar_reference=(
                CalendarReference.from_dict(data["calendar_reference"])
                if data.get("calendar_reference") is not None
                else None
            ),
            selection_rule=(
                UnderlyingSelectionRule.from_dict(data["selection_rule"])
                if data.get("selection_rule") is not None
                else None
            ),
            unit=data.get("unit"),
            currency=data.get("currency"),
            lot_size=_decode_value(data.get("lot_size")),
            contract_multiplier=_decode_value(data.get("contract_multiplier")),
            weight=_decode_value(data.get("weight")),
            ratio=_decode_value(data.get("ratio")),
            components=tuple(cls.from_dict(c) for c in (data.get("components") or ())),
            metadata=_decode_value(data.get("metadata") or {}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedUnderlying:
    """Deterministic result of resolving an underlying asset, contract, or observable."""

    underlying_id: str
    underlying_type: UnderlyingType
    selection_mechanism: UnderlyingSelectionMechanism
    is_tradable: bool
    source: UnderlyingReference | UnderlyingSpecification
    resolved_instrument: BaseInstrument | None = None
    resolved_instrument_id: InstrumentId | None = None
    resolved_product_id: ProductId | None = None
    resolved_prompt_code: str | None = None
    resolved_prompt_date: date | None = None
    resolved_delivery_period: DeliveryPeriod | None = None
    resolved_date_range: DateRange | None = None
    resolved_benchmark_id: str | None = None
    resolved_observation_id: str | None = None
    resolved_components: tuple[ResolvedUnderlying, ...] = ()
    resolved_target: Any = None
    quantity_basis: UnderlyingQuantityBasis | None = None
    effective_date: date | None = None
    as_of: UTCTimestamp | None = None
    calendar_id: str | None = None
    diagnostics: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "underlying_id", _text(self.underlying_id, "underlying_id"))
        object.__setattr__(self, "underlying_type", _coerce_underlying_type(self.underlying_type))
        object.__setattr__(self, "selection_mechanism", _coerce_mechanism(self.selection_mechanism))
        if not isinstance(self.is_tradable, bool):
            raise TypeError("is_tradable must be a bool")
        if self.resolved_instrument_id is not None:
            object.__setattr__(self, "resolved_instrument_id", InstrumentId(self.resolved_instrument_id))
        if self.resolved_product_id is not None:
            object.__setattr__(self, "resolved_product_id", ProductId(self.resolved_product_id))
        object.__setattr__(self, "resolved_prompt_code", _opt_text(self.resolved_prompt_code, "resolved_prompt_code"))
        object.__setattr__(self, "resolved_prompt_date", _coerce_date(self.resolved_prompt_date, "resolved_prompt_date"))
        object.__setattr__(self, "resolved_benchmark_id", _opt_text(self.resolved_benchmark_id, "resolved_benchmark_id"))
        object.__setattr__(self, "resolved_observation_id", _opt_text(self.resolved_observation_id, "resolved_observation_id"))
        object.__setattr__(self, "resolved_components", tuple(self.resolved_components))
        object.__setattr__(self, "effective_date", _coerce_date(self.effective_date, "effective_date"))
        object.__setattr__(self, "as_of", _coerce_utc(self.as_of, "as_of"))
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "diagnostics", _freeze_mapping(self.diagnostics, "diagnostics"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "underlying_id": self.underlying_id,
            "underlying_type": self.underlying_type.value,
            "selection_mechanism": self.selection_mechanism.value,
            "is_tradable": self.is_tradable,
            "resolved_instrument_id": str(self.resolved_instrument_id) if self.resolved_instrument_id is not None else None,
            "resolved_product_id": str(self.resolved_product_id) if self.resolved_product_id is not None else None,
            "resolved_prompt_code": self.resolved_prompt_code,
            "resolved_prompt_date": self.resolved_prompt_date.isoformat() if self.resolved_prompt_date is not None else None,
            "resolved_benchmark_id": self.resolved_benchmark_id,
            "resolved_observation_id": self.resolved_observation_id,
            "resolved_components": [c.to_dict() for c in self.resolved_components],
            "quantity_basis": self.quantity_basis.to_dict() if self.quantity_basis is not None else None,
            "effective_date": self.effective_date.isoformat() if self.effective_date is not None else None,
            "as_of": self.as_of.isoformat() if self.as_of is not None else None,
            "calendar_id": self.calendar_id,
            "diagnostics": _encode_value(self.diagnostics),
        }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_spec_from_ref(ref: UnderlyingReference) -> UnderlyingSpecification:
    meta = ref.metadata
    rule: UnderlyingSelectionRule | None = None
    raw_rule = meta.get("selection_rule")
    if isinstance(raw_rule, UnderlyingSelectionRule):
        rule = raw_rule
    elif isinstance(raw_rule, Mapping):
        rule = UnderlyingSelectionRule.from_dict(raw_rule)

    grade_ref = GradeReference(grade_id=str(meta["grade_id"])) if meta.get("grade_id") else None
    loc_ref = LocationReference(location_id=str(meta["location_id"])) if meta.get("location_id") else None
    prod_ref = ProductReference(product_id=ProductId(str(meta["product_id"]))) if meta.get("product_id") else None
    idx_ref = IndexReference(index_id=str(meta["index_id"])) if meta.get("index_id") else None
    obs_ref = ObservationReference(observation_id=str(meta["observation_id"])) if meta.get("observation_id") else None
    cal_ref = CalendarReference(calendar_id=str(meta["calendar_id"])) if meta.get("calendar_id") else None
    inst_ref = InstrumentReference(instrument_id=ref.instrument_id) if ref.instrument_id is not None else None
    bm_ref = (
        BenchmarkReference(
            benchmark_id=ref.benchmark_id,
            commodity_id=ref.commodity_id,
            unit=ref.unit,
            currency=ref.currency,
        )
        if ref.benchmark_id is not None
        else None
    )

    raw_tradable = meta.get("is_tradable")
    is_tradable = raw_tradable if isinstance(raw_tradable, bool) else None
    lot_size = _coerce_decimal(meta.get("lot_size"), "lot_size") if meta.get("lot_size") is not None else None
    mult = (
        _coerce_decimal(meta.get("contract_multiplier"), "contract_multiplier")
        if meta.get("contract_multiplier") is not None
        else None
    )
    ratio = _coerce_ratio(meta.get("ratio"), "ratio") if meta.get("ratio") is not None else None

    return UnderlyingSpecification(
        underlying_id=ref.reference_id,
        underlying_type=ref.underlying_type,
        is_tradable=is_tradable,
        commodity_id=ref.commodity_id,
        grade_reference=grade_ref,
        location_reference=loc_ref,
        instrument_reference=inst_ref,
        product_reference=prod_ref,
        specification_reference=ref.specification_reference,
        benchmark_reference=bm_ref,
        index_reference=idx_ref,
        observation_reference=obs_ref,
        calendar_reference=cal_ref,
        selection_rule=rule,
        unit=ref.unit,
        currency=ref.currency,
        lot_size=lot_size,
        contract_multiplier=mult,
        weight=ref.weight,
        ratio=ratio,
        metadata=meta,
    )


def _infer_selection_mechanism(spec: UnderlyingSpecification) -> UnderlyingSelectionMechanism:
    if spec.selection_rule is not None:
        return spec.selection_rule.mechanism
    if spec.components or spec.underlying_type in COMPOSITE_UNDERLYING_TYPES:
        return UnderlyingSelectionMechanism.COMPOSITE_REFERENCE
    if spec.instrument_reference is not None:
        return UnderlyingSelectionMechanism.EXPLICIT_INSTRUMENT
    if spec.product_reference is not None:
        return UnderlyingSelectionMechanism.EXPLICIT_PRODUCT
    if spec.benchmark_reference is not None or spec.underlying_type is UnderlyingType.BENCHMARK:
        return UnderlyingSelectionMechanism.BENCHMARK_REFERENCE
    return UnderlyingSelectionMechanism.EXPLICIT_PRODUCT if spec.specification_reference is not None else UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE


def _infer_measurement_basis(unit: str | None, underlying_type: UnderlyingType) -> str:
    if unit is not None:
        dim = _classify_unit_dimension(unit)
        if dim == "energy":
            return "energy"
        if dim == "power":
            return "rate"
        if dim in {"mass", "volume", "temperature"}:
            return dim
    if underlying_type in {UnderlyingType.INDEX, UnderlyingType.FREIGHT_INDEX, UnderlyingType.WEATHER_INDEX}:
        return "index_points"
    if underlying_type is UnderlyingType.ENTITLEMENT:
        return "entitlement"
    if underlying_type in {UnderlyingType.PHYSICAL_SERVICE, UnderlyingType.CAPACITY}:
        return "service_capacity"
    if underlying_type in {UnderlyingType.INTEREST_RATE, UnderlyingType.FX_RATE, UnderlyingType.RATIO}:
        return "rate_or_ratio"
    if underlying_type in {UnderlyingType.WEATHER_OBSERVATION, UnderlyingType.OBSERVATION, UnderlyingType.CUSTOM_OBSERVABLE}:
        return "observable"
    return "contractual"


def _extract_context_dates(
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None,
) -> tuple[date | None, UTCTimestamp | None]:
    if context is None:
        return None, None
    eff = getattr(context, "effective_date", None)
    as_of = getattr(context, "as_of", None)
    if eff is None and as_of is not None:
        eff = as_of.value.date()
    return eff, as_of


def _call_instrument_resolver(
    resolver: Any,
    instrument_id: InstrumentId | str,
    *,
    effective_date: date | None,
    as_of: UTCTimestamp | None,
) -> Any:
    if resolver is None:
        return None
    for method_name in ("get_instrument", "resolve_instrument", "resolve", "get"):
        fn = getattr(resolver, method_name, None)
        if callable(fn):
            try:
                return fn(instrument_id, effective_date=effective_date, as_of=as_of)
            except TypeError:
                try:
                    return fn(instrument_id)
                except TypeError:
                    continue
    if callable(resolver):
        try:
            return resolver(instrument_id, effective_date=effective_date, as_of=as_of)
        except TypeError:
            return resolver(instrument_id)
    return None


def _call_calendar_resolver(resolver: Any, calendar_id: str, *, effective_date: date | None, as_of: UTCTimestamp | None) -> Any:
    if resolver is None:
        return None
    for method_name in ("get_calendar", "resolve_calendar", "resolve", "get"):
        fn = getattr(resolver, method_name, None)
        if callable(fn):
            try:
                return fn(calendar_id, effective_date=effective_date, as_of=as_of)
            except TypeError:
                try:
                    return fn(calendar_id)
                except TypeError:
                    continue
    if callable(resolver):
        try:
            return resolver(calendar_id)
        except TypeError:
            return None
    return None


# ---------------------------------------------------------------------------
# Section 18.3 — Required public functions (9 functions)
# ---------------------------------------------------------------------------


def get_underlyings(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | UnderlyingSpecification | UnderlyingReference,
    *,
    include_legs: bool = True,
    include_components: bool = True,
) -> tuple[UnderlyingReference, ...]:
    """Return all distinct underlying references associated with an instrument, contract, or leg."""
    if isinstance(target, UnderlyingReference):
        return (target,)
    if isinstance(target, UnderlyingSpecification):
        out: list[UnderlyingReference] = [target.to_reference()]
        if include_components:
            for comp in target.components:
                out.extend(get_underlyings(comp, include_legs=include_legs, include_components=True))
            if target.selection_rule is not None:
                for comp in target.selection_rule.component_underlyings:
                    out.extend(get_underlyings(comp, include_legs=include_legs, include_components=True))
        return _dedupe_underlyings(out)
    if isinstance(target, InstrumentLeg):
        return (target.underlying_reference,) if target.underlying_reference is not None else ()
    if isinstance(target, InstrumentContract):
        refs: list[UnderlyingReference] = []
        if target.instrument is not None:
            refs.extend(get_underlyings(target.instrument, include_legs=include_legs, include_components=include_components))
        else:
            extra = getattr(target.terms, "parameters", {}).get("underlying_references")
            if isinstance(extra, (tuple, list)):
                for item in extra:
                    if isinstance(item, UnderlyingReference):
                        refs.append(item)
                    elif isinstance(item, UnderlyingSpecification):
                        refs.append(item.to_reference())
        return _dedupe_underlyings(refs)
    if isinstance(target, BaseInstrument):
        refs = list(target.underlying_references)
        if include_legs:
            for leg in getattr(target, "legs", ()):
                if leg.underlying_reference is not None:
                    refs.append(leg.underlying_reference)
        if include_components and isinstance(target, CompositeInstrument):
            for child in target.components:
                refs.extend(get_underlyings(child, include_legs=include_legs, include_components=True))
        return _dedupe_underlyings(refs)
    raise TypeError(f"Unsupported target type for get_underlyings: {type(target).__name__}")


def _dedupe_underlyings(items: Iterable[UnderlyingReference]) -> tuple[UnderlyingReference, ...]:
    seen: set[str] = set()
    ordered: list[UnderlyingReference] = []
    for ref in items:
        if ref.reference_id not in seen:
            seen.add(ref.reference_id)
            ordered.append(ref)
    return tuple(ordered)


def get_underlying(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | UnderlyingSpecification | UnderlyingReference,
    *,
    strict: bool = False,
) -> UnderlyingReference | None:
    """Return the primary underlying reference for an instrument, contract, or leg.

    If ``strict=True`` and multiple distinct underlyings exist, raises ``ValueError``.
    Returns ``None`` when the instrument has no declared underlying.
    """
    if isinstance(target, UnderlyingReference):
        return target
    if isinstance(target, UnderlyingSpecification):
        return target.to_reference()
    refs = get_underlyings(target, include_legs=True, include_components=True)
    if not refs:
        return None
    if strict and len(refs) > 1:
        raise ValueError(
            f"Target declares {len(refs)} distinct underlyings ({', '.join(r.reference_id for r in refs)}); "
            "use get_underlyings() for multi-underlying structures"
        )
    return refs[0]


def get_underlying_type(
    target: (
        BaseInstrument
        | InstrumentContract
        | InstrumentLeg
        | UnderlyingReference
        | UnderlyingSpecification
        | ResolvedUnderlying
    ),
) -> UnderlyingType:
    """Return the canonical :class:`UnderlyingType` for an underlying or instrument."""
    if isinstance(target, (UnderlyingReference, UnderlyingSpecification, ResolvedUnderlying)):
        return target.underlying_type
    primary = get_underlying(target)
    if primary is None:
        raise ValueError("Target has no declared underlying to determine UnderlyingType")
    return primary.underlying_type


def get_underlying_quantity_basis(
    target: (
        BaseInstrument
        | InstrumentContract
        | InstrumentLeg
        | UnderlyingReference
        | UnderlyingSpecification
        | ResolvedUnderlying
    ),
) -> UnderlyingQuantityBasis:
    """Return the contractual quantity and dimensional unit basis of an underlying."""
    if isinstance(target, ResolvedUnderlying):
        if target.quantity_basis is not None:
            return target.quantity_basis
        return get_underlying_quantity_basis(target.source)

    if isinstance(target, UnderlyingSpecification):
        return UnderlyingQuantityBasis(
            unit=target.unit,
            currency=target.currency,
            lot_size=target.lot_size,
            contract_multiplier=target.contract_multiplier,
            measurement_basis=_infer_measurement_basis(target.unit, target.underlying_type),
            is_tradable=bool(target.is_tradable),
            parameters={
                "underlying_id": target.underlying_id,
                "underlying_type": target.underlying_type.value,
            },
        )

    if isinstance(target, UnderlyingReference):
        return get_underlying_quantity_basis(_extract_spec_from_ref(target))

    if isinstance(target, InstrumentLeg):
        if target.underlying_reference is None:
            raise ValueError(f"Leg {target.leg_id!r} has no underlying_reference")
        basis = get_underlying_quantity_basis(target.underlying_reference)
        if basis.unit is None and target.quantity is not None:
            return UnderlyingQuantityBasis(
                unit=target.quantity.unit,
                currency=basis.currency or target.currency,
                lot_size=basis.lot_size,
                contract_multiplier=basis.contract_multiplier,
                measurement_basis=_infer_measurement_basis(target.quantity.unit, target.underlying_reference.underlying_type),
                is_tradable=basis.is_tradable,
                parameters=basis.parameters,
            )
        return basis

    primary = get_underlying(target)
    if primary is None:
        raise ValueError("Target has no declared underlying to derive quantity basis")
    basis = get_underlying_quantity_basis(primary)

    # Enrich with instrument/contract quantity unit or lot size if absent on the underlying ref
    inst = target.instrument if isinstance(target, InstrumentContract) else target
    terms = target.terms if isinstance(target, InstrumentContract) else (inst.terms if inst is not None else None)
    unit = basis.unit
    currency = basis.currency
    lot_size = basis.lot_size
    if terms is not None:
        if unit is None and terms.quantity is not None:
            unit = getattr(terms.quantity, "unit", None)
        if currency is None and terms.currency is not None:
            currency = terms.currency
        if lot_size is None and terms.quantity is not None:
            lot_size = (
                getattr(terms.quantity, "quantity_per_lot", None)
                or getattr(terms.quantity, "quantity_per_contract", None)
                or getattr(terms.quantity, "amount", None)
            )
    return UnderlyingQuantityBasis(
        unit=unit,
        currency=currency,
        lot_size=lot_size,
        contract_multiplier=basis.contract_multiplier,
        measurement_basis=_infer_measurement_basis(unit, primary.underlying_type),
        is_tradable=basis.is_tradable,
        parameters=basis.parameters,
    )


def resolve_underlying_reference(
    reference: UnderlyingReference | UnderlyingSpecification,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    selection_rule: UnderlyingSelectionRule | None = None,
    prompt_resolver: Callable[..., Any] | None = None,
    rolling_selector: Callable[..., Any] | None = None,
    custom_selector: Callable[..., Any] | None = None,
    condition_evaluator: Callable[..., Any] | None = None,
) -> ResolvedUnderlying:
    """Resolve an :class:`UnderlyingReference` or :class:`UnderlyingSpecification` deterministically.

    Delegates prompt-code resolution to Core Calendar (``resolve_prompt_code``)
    and rolling/relative contract selection to Core Calendar / supplied selectors.
    Never uses system wall-clock time and never requires a tradable ``InstrumentId``
    for non-tradable observables.
    """
    spec = reference if isinstance(reference, UnderlyingSpecification) else _extract_spec_from_ref(reference)
    rule = selection_rule or spec.selection_rule
    mechanism = rule.mechanism if rule is not None else _infer_selection_mechanism(spec)
    eff_date, as_of = _extract_context_dates(context)
    cal_id = (
        (rule.calendar_id if rule is not None else None)
        or (spec.calendar_reference.calendar_id if spec.calendar_reference is not None else None)
    )
    inst_resolver = getattr(context, "instrument_resolver", None) if context is not None else None
    cal_resolver = getattr(context, "calendar_resolver", None) if context is not None else None
    spec_resolver = getattr(context, "specification_resolver", None) if context is not None else None
    qty_basis = get_underlying_quantity_basis(spec)

    # 1. EXPLICIT_INSTRUMENT
    if mechanism is UnderlyingSelectionMechanism.EXPLICIT_INSTRUMENT:
        inst_ref = (rule.instrument_reference if rule is not None else None) or spec.instrument_reference
        if inst_ref is None:
            raise ValueError(
                f"Underlying {spec.underlying_id!r} uses EXPLICIT_INSTRUMENT but has no instrument_reference"
            )
        resolved_inst = _call_instrument_resolver(
            inst_resolver, inst_ref.instrument_id, effective_date=eff_date, as_of=as_of
        )
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_instrument=resolved_inst if isinstance(resolved_inst, BaseInstrument) else None,
            resolved_instrument_id=inst_ref.instrument_id,
            resolved_product_id=spec.product_reference.product_id if spec.product_reference is not None else None,
            resolved_target=resolved_inst if resolved_inst is not None else inst_ref,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value, "resolved_via_context": resolved_inst is not None},
        )

    # 2. EXPLICIT_PRODUCT
    if mechanism is UnderlyingSelectionMechanism.EXPLICIT_PRODUCT:
        prod_id = (
            rule.product_reference.product_id
            if rule is not None and rule.product_reference is not None
            else (spec.product_reference.product_id if spec.product_reference is not None else None)
        )
        if prod_id is None and spec.specification_reference is None:
            raise ValueError(
                f"Underlying {spec.underlying_id!r} uses EXPLICIT_PRODUCT but has no product_reference or specification_reference"
            )
        resolved_target: Any = prod_id or spec.specification_reference
        if spec_resolver is not None and prod_id is not None:
            for m in ("get_product", "resolve", "get"):
                fn = getattr(spec_resolver, m, None)
                if callable(fn):
                    try:
                        found = fn(prod_id)
                        if found is not None:
                            resolved_target = found
                            break
                    except Exception:
                        pass
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_product_id=prod_id,
            resolved_target=resolved_target,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value},
        )

    # 3. FIXED_CONTRACT_MONTH (delegated to Core Calendar prompts.resolution)
    if mechanism is UnderlyingSelectionMechanism.FIXED_CONTRACT_MONTH:
        if rule is None or not rule.contract_month:
            raise ValueError(f"Underlying {spec.underlying_id!r} requires contract_month for FIXED_CONTRACT_MONTH")
        cal_obj = _call_calendar_resolver(cal_resolver, cal_id, effective_date=eff_date, as_of=as_of) if cal_id else None
        prod_id = (
            rule.product_reference.product_id
            if rule.product_reference is not None
            else (spec.product_reference.product_id if spec.product_reference is not None else None)
        )
        if prompt_resolver is not None:
            prompt_res = prompt_resolver(
                rule.contract_month,
                reference_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                product_id=str(prod_id) if prod_id is not None else None,
            )
        else:
            prompt_ctx = PromptResolutionContext(
                reference_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                product_id=str(prod_id) if prod_id is not None else None,
                notation_profile=rule.notation_profile or "UNIVERSAL",
            )
            prompt_res = resolve_prompt_code(
                rule.contract_month,
                context=prompt_ctx,
                calendar=cal_obj,
            )
        resolved_dr: DateRange | None = None
        resolved_pdate: date | None = None
        if isinstance(prompt_res, date) and not isinstance(prompt_res, datetime):
            resolved_pdate = prompt_res
        elif isinstance(prompt_res, DateRange):
            resolved_dr = prompt_res
        else:
            try:
                resolved_dr = tenor_to_date_range(prompt_res)
            except Exception:
                resolved_dr = None
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_product_id=prod_id,
            resolved_prompt_code=rule.contract_month,
            resolved_prompt_date=resolved_pdate,
            resolved_date_range=resolved_dr,
            resolved_target=prompt_res,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value, "delegated_to": "core.calendar.prompts"},
        )

    # 4. FIXED_PROMPT_DATE
    if mechanism is UnderlyingSelectionMechanism.FIXED_PROMPT_DATE:
        if rule is None or rule.prompt_date is None:
            raise ValueError(f"Underlying {spec.underlying_id!r} requires prompt_date for FIXED_PROMPT_DATE")
        prod_id = (
            rule.product_reference.product_id
            if rule.product_reference is not None
            else (spec.product_reference.product_id if spec.product_reference is not None else None)
        )
        resolved_target = rule.prompt_date
        if prompt_resolver is not None:
            resolved_target = prompt_resolver(
                rule.prompt_date,
                reference_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                product_id=str(prod_id) if prod_id is not None else None,
            )
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_product_id=prod_id,
            resolved_prompt_date=rule.prompt_date,
            resolved_target=resolved_target,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value},
        )

    # 5-9. RELATIVE_CONTRACT_MONTH, FRONT_MONTH, NTH_ELIGIBLE_MONTH, DELIVERY_MATCHED_INSTRUMENT, ROLLING_REFERENCE
    # All prompt/rolling calculations remain owned by Core Calendar or supplied Calendar-backed selector.
    if mechanism in {
        UnderlyingSelectionMechanism.RELATIVE_CONTRACT_MONTH,
        UnderlyingSelectionMechanism.FRONT_MONTH,
        UnderlyingSelectionMechanism.NTH_ELIGIBLE_MONTH,
        UnderlyingSelectionMechanism.DELIVERY_MATCHED_INSTRUMENT,
        UnderlyingSelectionMechanism.ROLLING_REFERENCE,
    }:
        if eff_date is None and as_of is None:
            raise ValueError(
                f"Mechanism {mechanism.value!r} requires explicit effective_date or as_of in context "
                "(system wall-clock time is never used)"
            )
        prod_id = (
            rule.product_reference.product_id
            if rule is not None and rule.product_reference is not None
            else (spec.product_reference.product_id if spec.product_reference is not None else None)
        )
        if rolling_selector is not None:
            selected = rolling_selector(
                spec=spec,
                rule=rule,
                effective_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                context=context,
            )
            sel_inst: BaseInstrument | None = selected if isinstance(selected, BaseInstrument) else None
            sel_inst_id: InstrumentId | None = None
            if sel_inst is not None:
                sel_inst_id = sel_inst.instrument_id
            elif isinstance(selected, InstrumentId):
                sel_inst_id = selected
            elif isinstance(selected, InstrumentReference):
                sel_inst_id = selected.instrument_id
            elif isinstance(selected, Mapping) and selected.get("instrument_id") is not None:
                sel_inst_id = InstrumentId(str(selected["instrument_id"]))
            elif hasattr(selected, "contract_id"):
                sel_inst_id = InstrumentId(str(selected.contract_id))
            return ResolvedUnderlying(
                underlying_id=spec.underlying_id,
                underlying_type=spec.underlying_type,
                selection_mechanism=mechanism,
                is_tradable=bool(spec.is_tradable),
                source=reference,
                resolved_instrument=sel_inst,
                resolved_instrument_id=sel_inst_id,
                resolved_product_id=prod_id,
                resolved_delivery_period=rule.delivery_period if rule is not None else None,
                resolved_target=selected,
                quantity_basis=qty_basis,
                effective_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                diagnostics={"mechanism": mechanism.value, "delegated_to": "rolling_selector"},
            )

        if mechanism in {
            UnderlyingSelectionMechanism.RELATIVE_CONTRACT_MONTH,
            UnderlyingSelectionMechanism.FRONT_MONTH,
            UnderlyingSelectionMechanism.NTH_ELIGIBLE_MONTH,
        }:
            offset = (
                rule.relative_month_offset
                if (mechanism is UnderlyingSelectionMechanism.RELATIVE_CONTRACT_MONTH and rule is not None and rule.relative_month_offset is not None)
                else (1 if mechanism is UnderlyingSelectionMechanism.FRONT_MONTH else (rule.nth_eligible if rule is not None else 1))
            )
            if offset is None or offset < 1:
                raise ValueError(f"Mechanism {mechanism.value!r} requires a positive month offset or nth_eligible >= 1")
            rel_code = f"M+{offset}"
            cal_obj = _call_calendar_resolver(cal_resolver, cal_id, effective_date=eff_date, as_of=as_of) if cal_id else None
            prompt_ctx = PromptResolutionContext(
                reference_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                product_id=str(prod_id) if prod_id is not None else None,
                notation_profile=(rule.notation_profile if rule is not None else None) or "UNIVERSAL",
            )
            resolved_tenor = resolve_prompt_code(rel_code, context=prompt_ctx, calendar=cal_obj)
            resolved_dr = tenor_to_date_range(resolved_tenor)
            return ResolvedUnderlying(
                underlying_id=spec.underlying_id,
                underlying_type=spec.underlying_type,
                selection_mechanism=mechanism,
                is_tradable=bool(spec.is_tradable),
                source=reference,
                resolved_product_id=prod_id,
                resolved_prompt_code=rel_code,
                resolved_date_range=resolved_dr,
                resolved_target=resolved_tenor,
                quantity_basis=qty_basis,
                effective_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                diagnostics={"mechanism": mechanism.value, "delegated_to": "core.calendar.prompts"},
            )

        if mechanism is UnderlyingSelectionMechanism.DELIVERY_MATCHED_INSTRUMENT:
            if rule is None or rule.delivery_period is None:
                raise ValueError(
                    f"Underlying {spec.underlying_id!r} requires delivery_period for DELIVERY_MATCHED_INSTRUMENT"
                )
            return ResolvedUnderlying(
                underlying_id=spec.underlying_id,
                underlying_type=spec.underlying_type,
                selection_mechanism=mechanism,
                is_tradable=bool(spec.is_tradable),
                source=reference,
                resolved_product_id=prod_id,
                resolved_delivery_period=rule.delivery_period,
                resolved_date_range=rule.delivery_period.interval,
                resolved_target=rule.delivery_period,
                quantity_basis=qty_basis,
                effective_date=eff_date,
                as_of=as_of,
                calendar_id=cal_id,
                diagnostics={"mechanism": mechanism.value},
            )

        # ROLLING_REFERENCE without an explicit rolling_selector requires a Calendar rolling schedule callback
        raise ValueError(
            f"Underlying {spec.underlying_id!r} uses ROLLING_REFERENCE (roll_schedule_id="
            f"{rule.roll_schedule_id if rule is not None else None!r}); supply a Calendar-backed rolling_selector"
        )

    # 10. BENCHMARK_REFERENCE (non-tradable — no InstrumentId required)
    if mechanism is UnderlyingSelectionMechanism.BENCHMARK_REFERENCE:
        bm_ref = (rule.benchmark_reference if rule is not None else None) or spec.benchmark_reference
        bm_id = bm_ref.benchmark_id if bm_ref is not None else None
        obs_id = spec.observation_reference.observation_id if spec.observation_reference is not None else bm_id
        if bm_id is None and obs_id is None:
            raise ValueError(f"Underlying {spec.underlying_id!r} requires benchmark_reference for BENCHMARK_REFERENCE")
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_benchmark_id=bm_id,
            resolved_observation_id=obs_id,
            resolved_target=bm_ref or spec.observation_reference or spec,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id or (bm_ref.calendar_id if bm_ref is not None else None),
            diagnostics={"mechanism": mechanism.value, "non_tradable_observable": not bool(spec.is_tradable)},
        )

    # 11. COMPOSITE_REFERENCE (spread / basket)
    if mechanism is UnderlyingSelectionMechanism.COMPOSITE_REFERENCE:
        comps = (
            rule.component_underlyings
            if rule is not None and rule.component_underlyings
            else spec.components
        )
        if not comps:
            raise ValueError(f"Underlying {spec.underlying_id!r} uses COMPOSITE_REFERENCE but declares no components")
        resolved_comps = tuple(
            resolve_underlying_reference(
                c,
                context=context,
                prompt_resolver=prompt_resolver,
                rolling_selector=rolling_selector,
                custom_selector=custom_selector,
                condition_evaluator=condition_evaluator,
            )
            for c in comps
        )
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_components=resolved_comps,
            resolved_target=resolved_comps,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value, "component_count": len(resolved_comps)},
        )

    # 12. CONDITIONAL_REFERENCE
    if mechanism is UnderlyingSelectionMechanism.CONDITIONAL_REFERENCE:
        if condition_evaluator is None:
            raise ValueError(
                f"Underlying {spec.underlying_id!r} uses CONDITIONAL_REFERENCE "
                f"(condition={rule.condition_expression if rule is not None else None!r}); "
                "supply an explicit condition_evaluator"
            )
        chosen = condition_evaluator(spec=spec, rule=rule, context=context)
        if isinstance(chosen, (UnderlyingSpecification, UnderlyingReference)):
            sub = resolve_underlying_reference(
                chosen,
                context=context,
                prompt_resolver=prompt_resolver,
                rolling_selector=rolling_selector,
                custom_selector=custom_selector,
                condition_evaluator=condition_evaluator,
            )
            return ResolvedUnderlying(
                underlying_id=spec.underlying_id,
                underlying_type=sub.underlying_type,
                selection_mechanism=mechanism,
                is_tradable=sub.is_tradable,
                source=reference,
                resolved_instrument=sub.resolved_instrument,
                resolved_instrument_id=sub.resolved_instrument_id,
                resolved_product_id=sub.resolved_product_id,
                resolved_prompt_code=sub.resolved_prompt_code,
                resolved_prompt_date=sub.resolved_prompt_date,
                resolved_delivery_period=sub.resolved_delivery_period,
                resolved_date_range=sub.resolved_date_range,
                resolved_benchmark_id=sub.resolved_benchmark_id,
                resolved_observation_id=sub.resolved_observation_id,
                resolved_components=sub.resolved_components,
                resolved_target=sub.resolved_target,
                quantity_basis=sub.quantity_basis or qty_basis,
                effective_date=eff_date,
                as_of=as_of,
                calendar_id=sub.calendar_id or cal_id,
                diagnostics={"mechanism": mechanism.value, "selected_branch": sub.underlying_id},
            )
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=mechanism,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_target=chosen,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={"mechanism": mechanism.value},
        )

    # 13. CUSTOM_SELECTION_RULE (or direct non-tradable observable like weather/FX/interest-rate/physical commodity)
    if custom_selector is not None:
        selected = custom_selector(spec=spec, rule=rule, context=context)
        return ResolvedUnderlying(
            underlying_id=spec.underlying_id,
            underlying_type=spec.underlying_type,
            selection_mechanism=UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE,
            is_tradable=bool(spec.is_tradable),
            source=reference,
            resolved_target=selected,
            quantity_basis=qty_basis,
            effective_date=eff_date,
            as_of=as_of,
            calendar_id=cal_id,
            diagnostics={
                "mechanism": UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE.value,
                "custom_rule_id": rule.custom_rule_id if rule is not None else None,
            },
        )

    if rule is not None and rule.mechanism is UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE:
        raise ValueError(
            f"Underlying {spec.underlying_id!r} uses CUSTOM_SELECTION_RULE "
            f"(custom_rule_id={rule.custom_rule_id!r}); supply a custom_selector"
        )

    # Non-tradable reference asset (physical commodity, grade, location, weather, FX, interest rate, custom observable)
    return ResolvedUnderlying(
        underlying_id=spec.underlying_id,
        underlying_type=spec.underlying_type,
        selection_mechanism=mechanism,
        is_tradable=bool(spec.is_tradable),
        source=reference,
        resolved_benchmark_id=spec.benchmark_reference.benchmark_id if spec.benchmark_reference is not None else None,
        resolved_observation_id=(
            spec.observation_reference.observation_id if spec.observation_reference is not None else None
        ),
        resolved_target=spec,
        quantity_basis=qty_basis,
        effective_date=eff_date,
        as_of=as_of,
        calendar_id=cal_id,
        diagnostics={"mechanism": mechanism.value, "direct_non_tradable": not bool(spec.is_tradable)},
    )


def resolve_underlying(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | UnderlyingSpecification | UnderlyingReference,
    *,
    context: InstrumentContext | InstrumentResolutionContext | InstrumentHistoricalContext | None = None,
    selection_rule: UnderlyingSelectionRule | None = None,
    prompt_resolver: Callable[..., Any] | None = None,
    rolling_selector: Callable[..., Any] | None = None,
    custom_selector: Callable[..., Any] | None = None,
    condition_evaluator: Callable[..., Any] | None = None,
) -> ResolvedUnderlying:
    """Resolve the primary underlying of an instrument, contract, leg, or underlying specification."""
    if isinstance(target, (UnderlyingReference, UnderlyingSpecification)):
        return resolve_underlying_reference(
            target,
            context=context,
            selection_rule=selection_rule,
            prompt_resolver=prompt_resolver,
            rolling_selector=rolling_selector,
            custom_selector=custom_selector,
            condition_evaluator=condition_evaluator,
        )
    primary = get_underlying(target)
    if primary is None:
        raise ValueError("Target declares no underlying to resolve")
    return resolve_underlying_reference(
        primary,
        context=context,
        selection_rule=selection_rule,
        prompt_resolver=prompt_resolver,
        rolling_selector=rolling_selector,
        custom_selector=custom_selector,
        condition_evaluator=condition_evaluator,
    )


def get_underlying_dependencies(
    target: (
        BaseInstrument
        | InstrumentContract
        | InstrumentLeg
        | UnderlyingReference
        | UnderlyingSpecification
        | ResolvedUnderlying
    ),
    *,
    include_transitive: bool = True,
) -> tuple[InstrumentDependency, ...]:
    """Return structured upstream dependencies implied by an underlying (calendars, specs, instruments, observations)."""
    deps: list[InstrumentDependency] = []
    seen: set[tuple[str, str]] = set()

    def _add(dep: InstrumentDependency) -> None:
        key = (str(dep.dependency_type), dep.target_id)
        if key not in seen:
            seen.add(key)
            deps.append(dep)

    def _collect_spec(spec: UnderlyingSpecification, visited: set[str]) -> None:
        if spec.underlying_id in visited:
            return
        visited.add(spec.underlying_id)

        _add(
            InstrumentDependency(
                dependency_id=f"UND:{spec.underlying_id}",
                dependency_type=DependencyType.UNDERLYING,
                target_id=spec.underlying_id,
                required=True,
                description=f"{spec.underlying_type.value} underlying ({'tradable' if spec.is_tradable else 'non-tradable'})",
            )
        )
        if spec.instrument_reference is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"INST:{spec.instrument_reference.instrument_id}",
                    dependency_type=DependencyType.COMPONENT_INSTRUMENT,
                    target_id=str(spec.instrument_reference.instrument_id),
                    version=str(spec.instrument_reference.version) if spec.instrument_reference.version else None,
                    required=True,
                )
            )
        if spec.specification_reference is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"SPEC:{spec.specification_reference.specification_id}",
                    dependency_type=DependencyType.SPECIFICATION,
                    target_id=str(spec.specification_reference.specification_id),
                    version=str(spec.specification_reference.version),
                    required=True,
                )
            )
        if spec.calendar_reference is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"CAL:{spec.calendar_reference.calendar_id}",
                    dependency_type=DependencyType.CALENDAR,
                    target_id=spec.calendar_reference.calendar_id,
                    version=spec.calendar_reference.version,
                    required=True,
                )
            )
        if spec.benchmark_reference is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"OBS:BM:{spec.benchmark_reference.benchmark_id}",
                    dependency_type=DependencyType.OBSERVATION,
                    target_id=spec.benchmark_reference.benchmark_id,
                    version=spec.benchmark_reference.version,
                    required=True,
                )
            )
            if spec.benchmark_reference.calendar_id:
                _add(
                    InstrumentDependency(
                        dependency_id=f"CAL:{spec.benchmark_reference.calendar_id}",
                        dependency_type=DependencyType.CALENDAR,
                        target_id=spec.benchmark_reference.calendar_id,
                        required=True,
                    )
                )
        if spec.observation_reference is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"OBS:{spec.observation_reference.observation_id}",
                    dependency_type=DependencyType.OBSERVATION,
                    target_id=spec.observation_reference.observation_id,
                    version=spec.observation_reference.version,
                    required=True,
                )
            )
            if spec.observation_reference.calendar_id:
                _add(
                    InstrumentDependency(
                        dependency_id=f"CAL:{spec.observation_reference.calendar_id}",
                        dependency_type=DependencyType.CALENDAR,
                        target_id=spec.observation_reference.calendar_id,
                        required=True,
                    )
                )
        if spec.selection_rule is not None:
            r = spec.selection_rule
            if r.calendar_id:
                _add(
                    InstrumentDependency(
                        dependency_id=f"CAL:{r.calendar_id}",
                        dependency_type=DependencyType.CALENDAR,
                        target_id=r.calendar_id,
                        required=True,
                    )
                )
            if r.instrument_reference is not None:
                _add(
                    InstrumentDependency(
                        dependency_id=f"INST:{r.instrument_reference.instrument_id}",
                        dependency_type=DependencyType.COMPONENT_INSTRUMENT,
                        target_id=str(r.instrument_reference.instrument_id),
                        required=True,
                    )
                )
            if r.benchmark_reference is not None:
                _add(
                    InstrumentDependency(
                        dependency_id=f"OBS:BM:{r.benchmark_reference.benchmark_id}",
                        dependency_type=DependencyType.OBSERVATION,
                        target_id=r.benchmark_reference.benchmark_id,
                        required=True,
                    )
                )
            if include_transitive:
                for c in r.component_underlyings:
                    _collect_spec(c, visited)
        if include_transitive:
            for c in spec.components:
                _collect_spec(c, visited)

    visited: set[str] = set()
    if isinstance(target, ResolvedUnderlying):
        _collect_spec(
            target.source if isinstance(target.source, UnderlyingSpecification) else _extract_spec_from_ref(target.source),
            visited,
        )
        if target.resolved_instrument_id is not None:
            _add(
                InstrumentDependency(
                    dependency_id=f"INST:{target.resolved_instrument_id}",
                    dependency_type=DependencyType.COMPONENT_INSTRUMENT,
                    target_id=str(target.resolved_instrument_id),
                    required=True,
                )
            )
        if target.calendar_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"CAL:{target.calendar_id}",
                    dependency_type=DependencyType.CALENDAR,
                    target_id=target.calendar_id,
                    required=True,
                )
            )
        if include_transitive:
            for c in target.resolved_components:
                for d in get_underlying_dependencies(c, include_transitive=True):
                    _add(d)
    elif isinstance(target, UnderlyingSpecification):
        _collect_spec(target, visited)
    elif isinstance(target, UnderlyingReference):
        _collect_spec(_extract_spec_from_ref(target), visited)
    else:
        for ref in get_underlyings(target, include_legs=True, include_components=True):
            _collect_spec(_extract_spec_from_ref(ref), visited)

    return tuple(deps)


def validate_underlying(
    target: UnderlyingReference | UnderlyingSpecification | BaseInstrument | InstrumentContract,
) -> InstrumentValidationResult:
    """Validate structural and selection-rule integrity of an underlying (tradable or non-tradable).

    Explicitly permits non-tradable underlyings (weather observations, physical
    commodities, benchmarks, FX/interest rates, custom observables) without an
    ``InstrumentId``.
    """
    issues: list[InstrumentValidationIssue] = []

    specs: list[UnderlyingSpecification] = []
    if isinstance(target, UnderlyingSpecification):
        specs.append(target)
    elif isinstance(target, UnderlyingReference):
        specs.append(_extract_spec_from_ref(target))
    elif isinstance(target, (BaseInstrument, InstrumentContract)):
        refs = get_underlyings(target, include_legs=True, include_components=True)
        if not refs:
            issues.append(
                InstrumentValidationIssue(
                    code="MISSING_UNDERLYING",
                    message="Instrument declares no underlying references",
                    severity=ValidationSeverity.WARNING,
                    field_path="underlying_references",
                )
            )
        specs.extend(_extract_spec_from_ref(r) for r in refs)
    else:
        raise TypeError(f"Unsupported target for validate_underlying: {type(target).__name__}")

    for spec in specs:
        _validate_single_spec(spec, issues)

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )


def _validate_single_spec(spec: UnderlyingSpecification, issues: list[InstrumentValidationIssue]) -> None:
    ut = spec.underlying_type

    # Category-specific structural checks (never requiring InstrumentId for non-tradable underlyings!)
    if ut is UnderlyingType.GRADE and spec.grade_reference is None and spec.commodity_id is None and spec.specification_reference is None:
        issues.append(
            InstrumentValidationIssue(
                code="GRADE_UNDERLYING_MISSING_GRADE",
                message=f"Grade underlying {spec.underlying_id!r} should identify grade_reference, commodity_id, or specification_reference",
                severity=ValidationSeverity.ERROR,
                field_path="grade_reference",
            )
        )
    if ut is UnderlyingType.COMMODITY_LOCATION and spec.location_reference is None and "location_id" not in spec.metadata:
        issues.append(
            InstrumentValidationIssue(
                code="COMMODITY_LOCATION_MISSING_LOCATION",
                message=f"Commodity-location underlying {spec.underlying_id!r} requires location_reference",
                severity=ValidationSeverity.ERROR,
                field_path="location_reference",
            )
        )
    if ut in {UnderlyingType.SPREAD, UnderlyingType.BASKET}:
        comps = spec.components or (spec.selection_rule.component_underlyings if spec.selection_rule is not None else ())
        if len(comps) < 2 and spec.metadata.get("component_count", 0) < 2:
            issues.append(
                InstrumentValidationIssue(
                    code="COMPOSITE_UNDERLYING_TOO_FEW_COMPONENTS",
                    message=f"{ut.value} underlying {spec.underlying_id!r} should declare at least two components",
                    severity=ValidationSeverity.WARNING,
                    field_path="components",
                )
            )
    if ut is UnderlyingType.BENCHMARK and spec.benchmark_reference is None and spec.observation_reference is None:
        issues.append(
            InstrumentValidationIssue(
                code="BENCHMARK_UNDERLYING_MISSING_REFERENCE",
                message=f"Benchmark underlying {spec.underlying_id!r} should specify benchmark_reference or observation_reference",
                severity=ValidationSeverity.WARNING,
                field_path="benchmark_reference",
            )
        )

    # Selection-rule structural checks
    if spec.selection_rule is not None:
        rule = spec.selection_rule
        mech = rule.mechanism
        if mech is UnderlyingSelectionMechanism.EXPLICIT_INSTRUMENT and rule.instrument_reference is None and spec.instrument_reference is None:
            issues.append(
                InstrumentValidationIssue(
                    code="EXPLICIT_INSTRUMENT_MISSING_ID",
                    message=f"EXPLICIT_INSTRUMENT rule for {spec.underlying_id!r} requires instrument_reference",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.instrument_reference",
                )
            )
        elif mech is UnderlyingSelectionMechanism.EXPLICIT_PRODUCT and rule.product_reference is None and spec.product_reference is None:
            issues.append(
                InstrumentValidationIssue(
                    code="EXPLICIT_PRODUCT_MISSING_ID",
                    message=f"EXPLICIT_PRODUCT rule for {spec.underlying_id!r} requires product_reference",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.product_reference",
                )
            )
        elif mech is UnderlyingSelectionMechanism.FIXED_CONTRACT_MONTH and not rule.contract_month:
            issues.append(
                InstrumentValidationIssue(
                    code="FIXED_CONTRACT_MONTH_MISSING_VALUE",
                    message=f"FIXED_CONTRACT_MONTH rule for {spec.underlying_id!r} requires contract_month",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.contract_month",
                )
            )
        elif mech is UnderlyingSelectionMechanism.FIXED_PROMPT_DATE and rule.prompt_date is None:
            issues.append(
                InstrumentValidationIssue(
                    code="FIXED_PROMPT_DATE_MISSING_VALUE",
                    message=f"FIXED_PROMPT_DATE rule for {spec.underlying_id!r} requires prompt_date",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.prompt_date",
                )
            )
        elif mech is UnderlyingSelectionMechanism.RELATIVE_CONTRACT_MONTH and rule.relative_month_offset is None:
            issues.append(
                InstrumentValidationIssue(
                    code="RELATIVE_MONTH_MISSING_OFFSET",
                    message=f"RELATIVE_CONTRACT_MONTH rule for {spec.underlying_id!r} requires relative_month_offset",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.relative_month_offset",
                )
            )
        elif mech is UnderlyingSelectionMechanism.NTH_ELIGIBLE_MONTH and rule.nth_eligible is None:
            issues.append(
                InstrumentValidationIssue(
                    code="NTH_ELIGIBLE_MISSING_N",
                    message=f"NTH_ELIGIBLE_MONTH rule for {spec.underlying_id!r} requires nth_eligible >= 1",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.nth_eligible",
                )
            )
        elif mech is UnderlyingSelectionMechanism.DELIVERY_MATCHED_INSTRUMENT and rule.delivery_period is None:
            issues.append(
                InstrumentValidationIssue(
                    code="DELIVERY_MATCHED_MISSING_PERIOD",
                    message=f"DELIVERY_MATCHED_INSTRUMENT rule for {spec.underlying_id!r} requires delivery_period",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.delivery_period",
                )
            )
        elif mech is UnderlyingSelectionMechanism.ROLLING_REFERENCE and not (rule.roll_schedule_id or rule.calendar_id):
            issues.append(
                InstrumentValidationIssue(
                    code="ROLLING_REFERENCE_MISSING_SCHEDULE",
                    message=f"ROLLING_REFERENCE rule for {spec.underlying_id!r} requires roll_schedule_id or calendar_id",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.roll_schedule_id",
                )
            )
        elif mech is UnderlyingSelectionMechanism.BENCHMARK_REFERENCE and rule.benchmark_reference is None and spec.benchmark_reference is None:
            issues.append(
                InstrumentValidationIssue(
                    code="BENCHMARK_RULE_MISSING_BENCHMARK",
                    message=f"BENCHMARK_REFERENCE rule for {spec.underlying_id!r} requires benchmark_reference",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.benchmark_reference",
                )
            )
        elif mech is UnderlyingSelectionMechanism.COMPOSITE_REFERENCE and not (rule.component_underlyings or spec.components):
            issues.append(
                InstrumentValidationIssue(
                    code="COMPOSITE_RULE_MISSING_COMPONENTS",
                    message=f"COMPOSITE_REFERENCE rule for {spec.underlying_id!r} requires component_underlyings",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.component_underlyings",
                )
            )
        elif mech is UnderlyingSelectionMechanism.CONDITIONAL_REFERENCE and not rule.condition_expression:
            issues.append(
                InstrumentValidationIssue(
                    code="CONDITIONAL_RULE_MISSING_EXPRESSION",
                    message=f"CONDITIONAL_REFERENCE rule for {spec.underlying_id!r} requires condition_expression",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.condition_expression",
                )
            )
        elif mech is UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE and not rule.custom_rule_id:
            issues.append(
                InstrumentValidationIssue(
                    code="CUSTOM_RULE_MISSING_ID",
                    message=f"CUSTOM_SELECTION_RULE for {spec.underlying_id!r} requires custom_rule_id",
                    severity=ValidationSeverity.ERROR,
                    field_path="selection_rule.custom_rule_id",
                )
            )

        for comp in rule.component_underlyings:
            _validate_single_spec(comp, issues)

    for comp in spec.components:
        _validate_single_spec(comp, issues)


def validate_underlying_compatibility(
    instrument: BaseInstrument | InstrumentContract,
    underlying: UnderlyingReference | UnderlyingSpecification | ResolvedUnderlying | None = None,
) -> InstrumentValidationResult:
    """Validate economic, physical, dimensional, and currency compatibility between an instrument and its underlying."""
    inst = instrument.instrument if isinstance(instrument, InstrumentContract) else instrument
    terms = instrument.terms if isinstance(instrument, InstrumentContract) else (inst.terms if inst is not None else None)
    issues: list[InstrumentValidationIssue] = []

    if underlying is None:
        refs = get_underlyings(instrument, include_legs=True, include_components=True)
        if not refs:
            return InstrumentValidationResult(
                is_valid=False,
                issues=(
                    InstrumentValidationIssue(
                        code="NO_UNDERLYING_TO_VALIDATE",
                        message="Instrument has no declared underlying to validate compatibility against",
                        severity=ValidationSeverity.ERROR,
                        field_path="underlying_references",
                    ),
                ),
            )
        targets: list[UnderlyingSpecification] = [_extract_spec_from_ref(r) for r in refs]
    elif isinstance(underlying, ResolvedUnderlying):
        src = underlying.source
        targets = [src if isinstance(src, UnderlyingSpecification) else _extract_spec_from_ref(src)]
    elif isinstance(underlying, UnderlyingSpecification):
        targets = [underlying]
    elif isinstance(underlying, UnderlyingReference):
        targets = [_extract_spec_from_ref(underlying)]
    else:
        raise TypeError(f"Unsupported underlying type: {type(underlying).__name__}")

    inst_type = inst.instrument_type if inst is not None else None
    is_physical = (
        (inst_type in {InstrumentType.PHYSICAL, InstrumentType.STORAGE, InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION})
        or (inst is not None and InstrumentCapability.PHYSICALLY_SETTLEABLE in inst.capabilities)
        or (
            terms is not None
            and terms.settlement_definition is not None
            and terms.settlement_definition.settlement_method == "physical"
        )
    )
    inst_unit = getattr(terms.quantity, "unit", None) if (terms is not None and terms.quantity is not None) else None
    inst_currency = terms.currency if terms is not None else None
    has_fx = bool(terms is not None and getattr(terms, "parameters", {}).get("fx_reference"))

    for spec in targets:
        # 1. Physical settlement vs purely financial/weather non-deliverable observables
        if is_physical and spec.underlying_type in _PURE_FINANCIAL_OBSERVABLE_TYPES:
            issues.append(
                InstrumentValidationIssue(
                    code="INCOMPATIBLE_PHYSICAL_UNDERLYING",
                    message=(
                        f"Physically settled instrument cannot deliver non-physical underlying "
                        f"{spec.underlying_id!r} ({spec.underlying_type.value})"
                    ),
                    severity=ValidationSeverity.ERROR,
                    field_path="underlying_references",
                )
            )

        # 2. Structural unit dimensional compatibility via Core Units
        if inst_unit is not None and spec.unit is not None and inst_unit.lower() != spec.unit.lower():
            inst_dim = _classify_unit_dimension(inst_unit)
            und_dim = _classify_unit_dimension(spec.unit)
            if inst_dim is not None and und_dim is not None:
                if inst_dim != und_dim:
                    # Mass vs volume/energy (e.g., tonnes vs bbl or MWh) requires explicit density/calorific conversion;
                    # completely unrelated dimensions (e.g., time vs volume) are an error.
                    dim_pair = {inst_dim, und_dim}
                    if dim_pair <= {"mass", "volume", "energy"}:
                        issues.append(
                            InstrumentValidationIssue(
                                code="UNDERLYING_UNIT_CONVERSION_REQUIRED",
                                message=(
                                    f"Instrument unit {inst_unit!r} ({inst_dim}) differs in dimension from "
                                    f"underlying unit {spec.unit!r} ({und_dim}); explicit physical conversion factor required"
                                ),
                                severity=ValidationSeverity.WARNING,
                                field_path="terms.quantity.unit",
                            )
                        )
                    else:
                        issues.append(
                            InstrumentValidationIssue(
                                code="INCOMPATIBLE_UNDERLYING_UNIT_DIMENSION",
                                message=(
                                    f"Instrument unit {inst_unit!r} ({inst_dim}) is dimensionally incompatible "
                                    f"with underlying unit {spec.unit!r} ({und_dim})"
                                ),
                                severity=ValidationSeverity.ERROR,
                                field_path="terms.quantity.unit",
                            )
                        )
            else:
                # Non-registered custom unit string: emit informational warning if mismatched
                issues.append(
                    InstrumentValidationIssue(
                        code="UNREGISTERED_UNIT_MISMATCH",
                        message=f"Instrument unit {inst_unit!r} differs from underlying unit {spec.unit!r}",
                        severity=ValidationSeverity.WARNING,
                        field_path="terms.quantity.unit",
                    )
                )

        # 3. Currency divergence without explicit FX reference
        if inst_currency is not None and spec.currency is not None and inst_currency != spec.currency and not has_fx:
            issues.append(
                InstrumentValidationIssue(
                    code="UNDERLYING_CURRENCY_MISMATCH",
                    message=(
                        f"Instrument currency {inst_currency!r} differs from underlying currency {spec.currency!r} "
                        "without an explicit FX conversion reference"
                    ),
                    severity=ValidationSeverity.WARNING,
                    field_path="terms.currency",
                )
            )

        # 4. Option on futures exercise outcome compatibility
        if inst_type is InstrumentType.OPTION and terms is not None and terms.settlement_definition is not None:
            if terms.settlement_definition.settlement_method == "futures" and spec.underlying_type not in {
                UnderlyingType.FUTURE,
                UnderlyingType.FUTURES_PRODUCT,
            }:
                issues.append(
                    InstrumentValidationIssue(
                        code="INCOMPATIBLE_FUTURES_OPTION_UNDERLYING",
                        message=(
                            f"Futures-settled option expects a FUTURE or FUTURES_PRODUCT underlying, "
                            f"got {spec.underlying_type.value!r}"
                        ),
                        severity=ValidationSeverity.ERROR,
                        field_path="underlying_references",
                    )
                )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )

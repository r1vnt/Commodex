"""Core pricing convention types and unified contractual price construction.

Constructs contractual prices across all 15 supported pricing methods
independently of fair-value modelling or forward curve valuation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..enums import RoundingMode
from ..settlement.averaging import AveragingObservation, CustomAggregator
from ..settlement.rounding import round_decimal
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .averaging import PricingAveragingRule, evaluate_average_price
from .differentials import BenchmarkDifferentialRule, evaluate_benchmark_differential_price
from .enums import PricingMethod, PricingWindowAnchor
from .escalation import EscalationRule, evaluate_escalated_price
from .fallback import PricingFallbackRule
from .fixed import FixedPriceRule, evaluate_fixed_price
from .floating import FloatingPriceRule, FloatingReferenceInput, evaluate_floating_price
from .formula import (
    CostComponent,
    CostPlusRule,
    CustomPriceRule,
    LinearFormulaRule,
    TieredPriceRule,
    evaluate_cost_plus_price,
    evaluate_custom_price,
    evaluate_linear_formula,
    evaluate_tiered_price,
)
from .price_limits import PriceLimitRule, apply_price_limits
from .pricing_windows import PricingWindowRule
from .provisional import ProvisionalPricingRule, evaluate_provisional_price

__all__ = [
    "PricingContext",
    "PricingConvention",
    "PricingMethod",
    "PricingReference",
    "PricingResult",
    "PricingWindowAnchor",
    "evaluate_pricing_convention",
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


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class PricingReference:
    """Explicit identifier and optional version for a pricing convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class PricingContext:
    """Contextual contractual inputs for evaluating a pricing convention."""

    contract_id: str | None = None
    commodity_id: str | None = None
    pricing_date: date | None = None
    anchor_date: date | None = None
    quantity: Decimal | None = None
    currency: str | None = None
    calendar_id: str | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_id", "commodity_id", "currency", "calendar_id"):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.pricing_date is not None:
            _exact_date(self.pricing_date, "pricing_date")
        if self.anchor_date is not None:
            _exact_date(self.anchor_date, "anchor_date")
        if self.quantity is not None:
            qty = _decimal(self.quantity, "quantity")
            if qty < 0:
                raise ValueError("quantity cannot be negative")
            object.__setattr__(self, "quantity", qty)
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PricingConvention:
    """Declarative contractual pricing convention independent of fair-value modelling."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    method: PricingMethod | str
    currency: str
    price_unit: str
    window_rule: PricingWindowRule | None = None
    fixed_rule: FixedPriceRule | None = None
    floating_rule: FloatingPriceRule | None = None
    differential_rule: BenchmarkDifferentialRule | None = None
    averaging_rule: PricingAveragingRule | None = None
    formula_rule: LinearFormulaRule | None = None
    escalation_rule: EscalationRule | None = None
    tiered_rule: TieredPriceRule | None = None
    cost_plus_rule: CostPlusRule | None = None
    custom_rule: CustomPriceRule | None = None
    limit_rule: PriceLimitRule | None = None
    provisional_rule: ProvisionalPricingRule | None = None
    fallback_rule: PricingFallbackRule | None = None
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "method", PricingMethod(self.method))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))

        type_checks = (
            ("window_rule", PricingWindowRule),
            ("fixed_rule", FixedPriceRule),
            ("floating_rule", FloatingPriceRule),
            ("differential_rule", BenchmarkDifferentialRule),
            ("averaging_rule", PricingAveragingRule),
            ("formula_rule", LinearFormulaRule),
            ("escalation_rule", EscalationRule),
            ("tiered_rule", TieredPriceRule),
            ("cost_plus_rule", CostPlusRule),
            ("custom_rule", CustomPriceRule),
            ("limit_rule", PriceLimitRule),
            ("provisional_rule", ProvisionalPricingRule),
            ("fallback_rule", PricingFallbackRule),
        )
        for attr, expected_cls in type_checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected_cls):
                raise TypeError(f"{attr} must be a {expected_cls.__name__}")

        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> PricingReference:
        return PricingReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class PricingResult:
    """Auditable outcome of constructing a contractual price under a convention."""

    convention_id: ConventionId
    reference_version: ConventionVersion
    method: PricingMethod
    price: Decimal
    unrounded_price: Decimal
    currency: str
    price_unit: str
    is_provisional: bool = False
    was_capped: bool = False
    was_floored: bool = False
    used_fallback: bool = False
    window_anchor: PricingWindowAnchor | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _freeze(self.metadata))


def evaluate_pricing_convention(
    convention: PricingConvention,
    *,
    context: PricingContext | None = None,
    floating_reference: FloatingReferenceInput | None = None,
    benchmark_price: Decimal | int | None = None,
    observations: Iterable[AveragingObservation] = (),
    formula_inputs: Mapping[str, Decimal | int] | None = None,
    escalation_periods: int = 0,
    current_index_value: Decimal | int | None = None,
    quantity: Decimal | int | None = None,
    cost_components: Iterable[CostComponent] = (),
    estimated_price: Decimal | int | None = None,
    base_price: Decimal | int | None = None,
    custom_inputs: Mapping[str, object] | None = None,
    custom_aggregator: CustomAggregator | None = None,
) -> PricingResult:
    """Construct a contractual price under ``convention`` (independent of fair-value models)."""
    if not isinstance(convention, PricingConvention):
        raise TypeError("convention must be a PricingConvention")
    if context is not None and not isinstance(context, PricingContext):
        raise TypeError("context must be a PricingContext")

    method = cast(PricingMethod, convention.method)
    pricing_date = context.pricing_date if context is not None else None
    eff_qty = quantity if quantity is not None else (context.quantity if context is not None else None)
    is_provisional = False
    meta: dict[str, object] = {}

    if method is PricingMethod.FIXED_PRICE:
        if convention.fixed_rule is None:
            raise ValueError("FIXED_PRICE convention requires fixed_rule")
        raw_price = evaluate_fixed_price(convention.fixed_rule, pricing_date=pricing_date)
    elif method in {
        PricingMethod.FLOATING_PRICE,
        PricingMethod.INDEX_LINKED_PRICE,
        PricingMethod.LAGGED_INDEX_PRICE,
    }:
        if convention.floating_rule is None:
            raise ValueError(f"{method.value} convention requires floating_rule")
        if floating_reference is None:
            raise ValueError(f"{method.value} evaluation requires floating_reference")
        raw_price = evaluate_floating_price(convention.floating_rule, floating_reference)
        meta["benchmark_id"] = convention.floating_rule.benchmark_id
    elif method is PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL:
        if convention.differential_rule is None:
            raise ValueError("BENCHMARK_PLUS_DIFFERENTIAL convention requires differential_rule")
        if benchmark_price is None:
            raise ValueError("BENCHMARK_PLUS_DIFFERENTIAL evaluation requires benchmark_price")
        diff_res = evaluate_benchmark_differential_price(convention.differential_rule, benchmark_price)
        raw_price = diff_res.physical_price
        meta["benchmark_id"] = convention.differential_rule.benchmark_id
        meta["differential_count"] = len(diff_res.applied)
    elif method is PricingMethod.AVERAGE_PRICE:
        if convention.averaging_rule is None:
            raise ValueError("AVERAGE_PRICE convention requires averaging_rule")
        avg_res = evaluate_average_price(
            convention.averaging_rule, observations, custom_aggregator=custom_aggregator
        )
        raw_price = avg_res.price
        meta["observation_count"] = avg_res.observation_count
    elif method is PricingMethod.FORMULA_PRICE:
        if convention.formula_rule is None:
            raise ValueError("FORMULA_PRICE convention requires formula_rule")
        if formula_inputs is None:
            raise ValueError("FORMULA_PRICE evaluation requires formula_inputs")
        raw_price = evaluate_linear_formula(convention.formula_rule, formula_inputs)
    elif method is PricingMethod.ESCALATING_PRICE:
        if convention.escalation_rule is None:
            raise ValueError("ESCALATING_PRICE convention requires escalation_rule")
        raw_price = evaluate_escalated_price(
            convention.escalation_rule,
            periods=escalation_periods,
            current_index_value=current_index_value,
            effective_date=pricing_date,
        )
    elif method is PricingMethod.PROVISIONAL_PRICE:
        if convention.provisional_rule is None:
            raise ValueError("PROVISIONAL_PRICE convention requires provisional_rule")
        if estimated_price is None:
            raise ValueError("PROVISIONAL_PRICE evaluation requires estimated_price")
        prov_eval = evaluate_provisional_price(convention.provisional_rule, estimated_price)
        raw_price = prov_eval.provisional_price
        is_provisional = True
        meta["finalisation_trigger"] = prov_eval.finalisation_trigger
    elif method is PricingMethod.TIERED_PRICE:
        if convention.tiered_rule is None:
            raise ValueError("TIERED_PRICE convention requires tiered_rule")
        if eff_qty is None:
            raise ValueError("TIERED_PRICE evaluation requires quantity")
        raw_price = evaluate_tiered_price(convention.tiered_rule, eff_qty)
        meta["tier_mode"] = convention.tiered_rule.mode.value
    elif method in {
        PricingMethod.CAPPED_PRICE,
        PricingMethod.FLOORED_PRICE,
        PricingMethod.COLLARED_PRICE,
    }:
        if convention.limit_rule is None:
            raise ValueError(f"{method.value} convention requires limit_rule")
        if base_price is not None:
            raw_price = _decimal(base_price, "base_price")
        elif floating_reference is not None and convention.floating_rule is not None:
            raw_price = evaluate_floating_price(convention.floating_rule, floating_reference)
        else:
            raise ValueError(
                f"{method.value} evaluation requires base_price (or floating_rule + floating_reference)"
            )
    elif method is PricingMethod.COST_PLUS_PRICE:
        if convention.cost_plus_rule is None:
            raise ValueError("COST_PLUS_PRICE convention requires cost_plus_rule")
        raw_price = evaluate_cost_plus_price(convention.cost_plus_rule, cost_components)
    elif method is PricingMethod.CUSTOM_PRICE:
        if convention.custom_rule is None:
            raise ValueError("CUSTOM_PRICE convention requires custom_rule")
        raw_price = evaluate_custom_price(convention.custom_rule, custom_inputs)
    else:
        raise ValueError(f"Unsupported pricing method: {method!r}")

    was_capped = False
    was_floored = False
    if convention.limit_rule is not None:
        lim_res = apply_price_limits(raw_price, convention.limit_rule)
        raw_price = lim_res.effective_price
        was_capped = lim_res.was_capped
        was_floored = lim_res.was_floored
        meta["limit_adjustment"] = lim_res.adjustment

    final_price = (
        round_decimal(
            raw_price,
            mode=convention.rounding_mode or RoundingMode.HALF_UP,
            decimal_places=convention.decimal_places,
        )
        if convention.decimal_places is not None
        else raw_price
    )

    anchor = (
        cast(PricingWindowAnchor, convention.window_rule.anchor)
        if convention.window_rule is not None
        else None
    )

    return PricingResult(
        convention_id=cast(ConventionId, convention.convention_id),
        reference_version=cast(ConventionVersion, convention.version),
        method=method,
        price=final_price,
        unrounded_price=raw_price,
        currency=convention.currency,
        price_unit=convention.price_unit,
        is_provisional=is_provisional,
        was_capped=was_capped,
        was_floored=was_floored,
        used_fallback=False,
        window_anchor=anchor,
        metadata=meta,
    )

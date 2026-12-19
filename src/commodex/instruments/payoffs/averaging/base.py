"""Shared base abstractions and observables/fixings adapters for averaging & Asian payoffs (Section 9)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ..base import NonLinearPayoff, PayoffCapability
from ..enums import (
    BoundaryTreatment,
    ExerciseTreatment,
    PayoffRight,
)
from ..linear.base import (
    QuotationScale,
    RoundingConfig,
    _normalize_ccy,
    validate_contract_multiplier,
)
from ...observables.aggregation.types import AggregationInput, AggregationResult
from ...observables.enums import ObservationStatus
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue, _exact_decimal
from ..vanilla.base import OptionPositionSide, VanillaSettlementMethod

__all__ = (
    "AveragingMethod",
    "AverageEvaluationResult",
    "fixing_series_to_aggregation_inputs",
    "coerce_aggregation_inputs",
    "resolve_averaging_source",
    "BaseAveragingPayoff",
)


class AveragingMethod(StrEnum):
    """Supported contractual averaging methodologies (Section 9.3)."""

    ARITHMETIC = "arithmetic"
    GEOMETRIC = "geometric"
    WEIGHTED = "weighted"
    VOLUME_WEIGHTED = "volume_weighted"
    QUANTITY_WEIGHTED = "quantity_weighted"
    TIME_WEIGHTED = "time_weighted"
    DELIVERY_WEIGHTED = "delivery_weighted"
    HARMONIC = "harmonic"
    MEDIAN = "median"
    TRIMMED = "trimmed"


@dataclass(frozen=True, slots=True, kw_only=True)
class AverageEvaluationResult:
    """Structured result of evaluating a contractual average (never confusing partial average with final average)."""

    method: AveragingMethod
    is_complete: bool
    value: Decimal | None
    unit: str | None = None
    currency: str | None = None
    observation_count: int = 0
    expected_count: int = 0
    realised_weight: Decimal = Decimal("0")
    outstanding_weight: Decimal = Decimal("0")
    total_weight: Decimal = Decimal("0")
    revision_policy: str | None = None
    finality_statuses: tuple[str, ...] = ()
    all_final: bool = True
    unresolved_ids: tuple[str, ...] = ()
    aggregation_result: AggregationResult | None = None


def fixing_series_to_aggregation_inputs(
    series: FixingSeries,
    *,
    default_unit: str = "1",
    default_currency: str | None = None,
) -> tuple[AggregationInput, ...]:
    """Convert accepted entries of an ``observables.fixings.FixingSeries`` into ``AggregationInput`` items."""
    if not isinstance(series, FixingSeries):
        raise TypeError(f"Expected FixingSeries (got {type(series).__name__})")
    items: list[AggregationInput] = []
    for entry in series.entries:
        if entry.is_accepted and entry.accepted_record is not None:
            rec = entry.accepted_record
            items.append(
                AggregationInput(
                    observation_id=rec.fixing_id,
                    value=rec.value,
                    unit=rec.unit or entry.requirement.required_unit or default_unit,
                    currency=rec.currency or entry.requirement.required_currency or default_currency,
                    weight=entry.requirement.weight,
                    observation_date=entry.requirement.observation_key.observation_date,
                    timestamp=rec.observed_at,
                    available_at=rec.available_at,
                    revision=rec.revision,
                    status=rec.status,
                    is_eligible=True,
                )
            )
    return tuple(items)


def coerce_aggregation_inputs(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    unit: str = "1",
    currency: str | None = None,
    weights: Sequence[Decimal | int | str] | None = None,
) -> tuple[AggregationInput, ...]:
    """Normalise a ``FixingSeries``, ``AggregationInput`` sequence, or raw values into ``AggregationInput`` items."""
    if isinstance(observations, FixingSeries):
        return fixing_series_to_aggregation_inputs(observations, default_unit=unit, default_currency=currency)

    if weights is not None and len(weights) != len(observations):
        raise ValueError(f"weights length ({len(weights)}) must match observations length ({len(observations)})")

    out: list[AggregationInput] = []
    for idx, item in enumerate(observations):
        w = _exact_decimal(weights[idx], f"weights[{idx}]") if weights is not None else None
        if isinstance(item, AggregationInput):
            if w is not None and item.weight is None:
                item = AggregationInput(
                    observation_id=item.observation_id,
                    value=item.value,
                    unit=item.unit,
                    currency=item.currency,
                    weight=w,
                    volume=item.volume,
                    quantity=item.quantity,
                    duration_hours=item.duration_hours,
                    delivery_hours=item.delivery_hours,
                    observation_date=item.observation_date,
                    timestamp=item.timestamp,
                    available_at=item.available_at,
                    revision=item.revision,
                    status=item.status,
                    is_eligible=item.is_eligible,
                    is_additive=item.is_additive,
                    group_key=item.group_key,
                    source_reference=item.source_reference,
                    metadata=item.metadata,
                )
            out.append(item)
        elif isinstance(item, DimensionalValue):
            out.append(
                AggregationInput(
                    observation_id=f"obs-{idx + 1}",
                    value=item.value,
                    unit=item.unit,
                    currency=currency,
                    weight=w,
                    status=ObservationStatus.FINAL,
                )
            )
        else:
            out.append(
                AggregationInput(
                    observation_id=f"obs-{idx + 1}",
                    value=_exact_decimal(item, f"observations[{idx}]"),
                    unit=unit,
                    currency=currency,
                    weight=w,
                    status=ObservationStatus.FINAL,
                )
            )
    return tuple(out)


def resolve_averaging_source(context: Any, key: str) -> Any:
    """Look up a ``FixingSeries`` or sequence of ``AggregationInput`` / values from ``context``."""
    if context is None:
        return None
    if isinstance(context, Mapping):
        return context.get(key)
    if hasattr(context, "get_observation_value") and callable(context.get_observation_value):
        val, ok, _ = context.get_observation_value(key)
        if ok:
            return val
    return None


@dataclass(frozen=True, kw_only=True)
class BaseAveragingPayoff(NonLinearPayoff):
    """Common immutable base class for Asian and average-price commodity payoffs (Section 9)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    currency: str
    averaging_method: AveragingMethod = AveragingMethod.ARITHMETIC
    right: PayoffRight = PayoffRight.CALL
    settlement_method: VanillaSettlementMethod = VanillaSettlementMethod.CASH
    exercise_treatment: ExerciseTreatment = ExerciseTreatment.AUTOMATIC
    boundary_treatment: BoundaryTreatment = BoundaryTreatment.STRICT
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    contract_multiplier: Decimal = Decimal("1")
    quotation_scale: QuotationScale | None = None
    rounding: RoundingConfig | None = None
    allow_negative_prices: bool = True
    allow_negative_strikes: bool = True
    require_all_final: bool = False
    revision_policy: str = "latest_available"
    trim_fraction: Decimal = Decimal("0")
    price_unit: str = "1"

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        am = (
            self.averaging_method
            if isinstance(self.averaging_method, AveragingMethod)
            else AveragingMethod(str(self.averaging_method))
        )
        object.__setattr__(self, "averaging_method", am)
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        if r not in (PayoffRight.CALL, PayoffRight.PUT):
            raise ValueError(f"Averaging option right must be CALL or PUT (got {r!r})")
        object.__setattr__(self, "right", r)
        sm = (
            self.settlement_method
            if isinstance(self.settlement_method, VanillaSettlementMethod)
            else VanillaSettlementMethod(str(self.settlement_method))
        )
        object.__setattr__(self, "settlement_method", sm)
        et = (
            self.exercise_treatment
            if isinstance(self.exercise_treatment, ExerciseTreatment)
            else ExerciseTreatment(str(self.exercise_treatment))
        )
        object.__setattr__(self, "exercise_treatment", et)
        bt = (
            self.boundary_treatment
            if isinstance(self.boundary_treatment, BoundaryTreatment)
            else BoundaryTreatment(str(self.boundary_treatment))
        )
        object.__setattr__(self, "boundary_treatment", bt)
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        tf = _exact_decimal(self.trim_fraction, "trim_fraction")
        if tf < Decimal("0") or tf >= Decimal("0.5"):
            raise ValueError(f"trim_fraction must lie in [0, 0.5) (got {tf})")
        object.__setattr__(self, "trim_fraction", tf)

"""Shared observable-aware preparation, PIT eligibility, unit/currency compatibility, and status derivation (Section 31)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationStatus
from .coverage import compute_aggregation_coverage
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationProvenance,
    AggregationResult,
    ExcludedObservationRecord,
    MissingObservationHandling,
    _non_negative_decimal,
    _req_utc,
)

__all__ = (
    "BaseAggregator",
    "PreparedAggregationData",
    "prepare_aggregation_inputs",
    "build_aggregation_result",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class BaseAggregator(ABC):
    """Abstract base interface for observable-aware aggregators."""

    @property
    @abstractmethod
    def method(self) -> AggregationMethodKind:
        """Aggregation methodology implemented."""

    @abstractmethod
    def aggregate(self, observations: Sequence[AggregationInput]) -> AggregationResult:
        """Execute observable-aware aggregation returning a full :class:`AggregationResult`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PreparedAggregationData:
    """Validated, unit-aligned, PIT-filtered inputs ready for Core mathematical aggregation."""

    included: tuple[AggregationInput, ...]
    aligned_values: tuple[Decimal, ...]
    included_weights: tuple[Decimal, ...]
    excluded: tuple[ExcludedObservationRecord, ...]
    unit: str
    currency: str | None
    expected_count: int
    expected_weight: Decimal
    included_weight: Decimal
    aggregate_status: ObservationStatus
    as_of: date | datetime | None


def _is_pit_available(obs: AggregationInput, as_of: date | datetime | None) -> bool:
    if as_of is None or obs.available_at is None:
        return True
    if isinstance(as_of, datetime):
        return obs.available_at <= _req_utc(as_of, "as_of")
    return obs.available_at.date() <= as_of


def _align_unit(value: Decimal, src_unit: str, target_unit: str, *, allow_unit_conversion: bool) -> Decimal:
    if src_unit.strip().lower() == target_unit.strip().lower():
        return value
    if not allow_unit_conversion:
        raise ValueError(f"Incompatible units: {src_unit!r} vs {target_unit!r}")
    q = convert_units(Quantity(value, src_unit), target_unit)
    return q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))


def prepare_aggregation_inputs(
    observations: Sequence[AggregationInput],
    *,
    weight_extractor: Callable[[AggregationInput], Decimal | None] | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    require_additive: bool = False,
) -> PreparedAggregationData:
    """Filter, PIT-check, unit/currency-verify, and compute weight/status metadata for observations."""
    seq = tuple(observations)
    if not seq:
        raise ValueError("observations cannot be empty")
    for item in seq:
        if not isinstance(item, AggregationInput):
            raise TypeError("All elements must be AggregationInput instances")

    unit = target_unit or seq[0].unit
    currency = seq[0].currency
    for item in seq[1:]:
        if item.currency != currency:
            raise ValueError(
                f"Incompatible currencies on {item.observation_id!r}: {item.currency!r} vs {currency!r}"
            )

    included: list[AggregationInput] = []
    aligned_values: list[Decimal] = []
    inc_weights: list[Decimal] = []
    excluded: list[ExcludedObservationRecord] = []
    all_weights_sum = _ZERO

    for item in seq:
        w = weight_extractor(item) if weight_extractor is not None else _ONE
        if w is not None:
            all_weights_sum += w

        if item.status is ObservationStatus.WITHDRAWN:
            excluded.append(ExcludedObservationRecord(observation_id=item.observation_id, revision=item.revision, reason="withdrawn"))
            continue
        if not item.is_eligible:
            excluded.append(ExcludedObservationRecord(observation_id=item.observation_id, revision=item.revision, reason="ineligible"))
            continue
        if not _is_pit_available(item, as_of):
            excluded.append(ExcludedObservationRecord(observation_id=item.observation_id, revision=item.revision, reason="not_available_as_of"))
            continue
        if item.value is None:
            if missing_policy is MissingObservationHandling.RAISE:
                raise ValueError(f"Missing observation value on {item.observation_id!r} under missing_policy=RAISE")
            excluded.append(ExcludedObservationRecord(observation_id=item.observation_id, revision=item.revision, reason="missing_value"))
            continue
        if w is None:
            if missing_policy is MissingObservationHandling.RAISE:
                raise ValueError(f"Missing required weight on {item.observation_id!r} under missing_policy=RAISE")
            excluded.append(ExcludedObservationRecord(observation_id=item.observation_id, revision=item.revision, reason="missing_weight"))
            continue
        if require_additive and not item.is_additive:
            raise ValueError(f"Cannot aggregate non-additive observation {item.observation_id!r} with additive method")

        aligned = _align_unit(item.value, item.unit, unit, allow_unit_conversion=allow_unit_conversion)
        included.append(item)
        aligned_values.append(aligned)
        inc_weights.append(w)

    if not included:
        raise ValueError("No eligible observations remain for aggregation")

    exp_cnt = expected_count if expected_count is not None else len(seq)
    inc_w_sum = sum(inc_weights, _ZERO)
    exp_w_sum = _non_negative_decimal(expected_weight, "expected_weight") if expected_weight is not None else (
        all_weights_sum if all_weights_sum > _ZERO else inc_w_sum
    )

    # Derive preliminary vs final aggregate status
    has_prelim = any(i.status in (ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL) for i in included)
    is_partial = len(included) < exp_cnt or inc_w_sum < exp_w_sum
    if has_prelim or is_partial:
        agg_status = ObservationStatus.PRELIMINARY
    elif any(i.status is ObservationStatus.CORRECTED for i in included):
        agg_status = ObservationStatus.CORRECTED
    else:
        agg_status = ObservationStatus.FINAL

    return PreparedAggregationData(
        included=tuple(included),
        aligned_values=tuple(aligned_values),
        included_weights=tuple(inc_weights),
        excluded=tuple(excluded),
        unit=unit,
        currency=currency,
        expected_count=exp_cnt,
        expected_weight=exp_w_sum,
        included_weight=inc_w_sum,
        aggregate_status=agg_status,
        as_of=as_of,
    )


def build_aggregation_result(
    *,
    value: Decimal,
    prepared: PreparedAggregationData,
    method: AggregationMethodKind,
    methodology_reference: str,
    core_convention_used: str | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    notes: dict[str, object] | None = None,
) -> AggregationResult:
    """Assemble a complete :class:`AggregationResult` with coverage, versions, and provenance."""
    coverage = compute_aggregation_coverage(
        expected_count=prepared.expected_count,
        included_count=len(prepared.included),
        excluded_count=len(prepared.excluded),
        expected_weight=prepared.expected_weight,
        included_weight=prepared.included_weight,
    )
    versions = {obs.observation_id: obs.revision for obs in prepared.included}
    provenance = AggregationProvenance(
        method=method,
        as_of=prepared.as_of,
        observation_versions=versions,
        core_convention_used=core_convention_used,
        missing_policy=missing_policy,
        notes=notes or {},
    )
    return AggregationResult(
        value=value,
        unit=prepared.unit,
        currency=prepared.currency,
        included_observations=tuple(obs.observation_id for obs in prepared.included),
        excluded_observations=prepared.excluded,
        expected_weight=prepared.expected_weight,
        included_weight=prepared.included_weight,
        coverage=coverage,
        methodology_reference=methodology_reference,
        status=prepared.aggregate_status,
        provenance=provenance,
    )

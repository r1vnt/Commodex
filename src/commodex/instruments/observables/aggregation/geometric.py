"""Observable-aware geometric mean wrapper around Core Conventions averaging (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from ....core.conventions.settlement.averaging import (
    GeometricDomainPolicy,
    geometric_mean as core_geometric_mean,
)
from .base import build_aggregation_result, prepare_aggregation_inputs
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "GeometricDomainPolicy",
    "aggregate_geometric_mean",
)


def aggregate_geometric_mean(
    observations: Sequence[AggregationInput],
    *,
    domain_policy: GeometricDomainPolicy | str = GeometricDomainPolicy.STRICTLY_POSITIVE,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
    expected_count: int | None = None,
    expected_weight: Decimal | int | str | None = None,
    methodology_reference: str = "core.conventions.settlement.averaging.geometric_mean",
) -> AggregationResult:
    """Compute domain-validated geometric mean delegating math to Core Conventions (rejects negatives)."""
    prepared = prepare_aggregation_inputs(
        observations,
        as_of=as_of,
        missing_policy=missing_policy,
        target_unit=target_unit,
        allow_unit_conversion=allow_unit_conversion,
        expected_count=expected_count,
        expected_weight=expected_weight,
    )
    policy = domain_policy if isinstance(domain_policy, GeometricDomainPolicy) else GeometricDomainPolicy(str(domain_policy))
    val = core_geometric_mean(prepared.aligned_values, domain_policy=policy)
    return build_aggregation_result(
        value=val,
        prepared=prepared,
        method=AggregationMethodKind.GEOMETRIC_MEAN,
        methodology_reference=methodology_reference,
        core_convention_used="geometric_mean",
        missing_policy=missing_policy,
        notes={"domain_policy": policy.value},
    )

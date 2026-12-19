"""Core benchmark assessment constructors and bridge to price observables (Section 9)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.types import DeliveryPeriod
from ....core.conventions.benchmarks.identifiers import BenchmarkId, ProviderId
from ..enums import ObservationOrigin, ObservationStatus
from ..prices.enums import PriceSourceKind, PriceType
from ..prices.types import PriceObservation
from ..types import ObservableId, ObservableReference, ObservationWindow
from .enums import (
    AssessmentDiscoveryBasis,
    BenchmarkAssessmentType,
    DeliveryBasis,
    PublicationStatus,
)
from .types import BenchmarkDefinition, BenchmarkObservation

__all__ = (
    "BenchmarkObservation",
    "create_benchmark_assessment",
    "is_official_assessment",
    "assessment_to_price_observation",
)


def create_benchmark_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.OUTRIGHT,
    discovery_basis: AssessmentDiscoveryBasis | str = AssessmentDiscoveryBasis.HYBRID,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    publication_status: PublicationStatus | str = PublicationStatus.PUBLISHED,
    methodology_version: str | None = None,
    administrator: str | None = None,
    provider_id: ProviderId | str | None = None,
    delivery_basis: DeliveryBasis | str | None = None,
    delivery_period: DeliveryPeriod | str | None = None,
    location: str | None = None,
    grade: str | None = None,
    basis_benchmark_id: BenchmarkId | str | None = None,
    assessment_window: ObservationWindow | None = None,
    low: Decimal | int | str | None = None,
    high: Decimal | int | str | None = None,
    observed_at: datetime | None = None,
    published_at: datetime | None = None,
    available_at: datetime | None = None,
    revised_at: datetime | None = None,
    metadata: Mapping[str, Any] | None = None,
    definition: BenchmarkDefinition | None = None,
) -> BenchmarkObservation:
    """Create a :class:`BenchmarkObservation`, optionally inheriting metadata from a :class:`BenchmarkDefinition`."""
    if definition is not None:
        if not isinstance(definition, BenchmarkDefinition):
            raise TypeError("definition must be a BenchmarkDefinition or None")
        methodology_version = methodology_version or definition.methodology_version
        administrator = administrator or definition.administrator
        provider_id = provider_id or definition.provider_id
        delivery_basis = delivery_basis or definition.delivery_basis
        delivery_period = delivery_period or definition.delivery_period
        location = location or definition.location
        grade = grade or definition.grade
    return BenchmarkObservation(
        benchmark_id=benchmark_id,
        reference_date=reference_date,
        value=value,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        assessment_type=assessment_type,
        discovery_basis=discovery_basis,
        status=status,
        publication_status=publication_status,
        methodology_version=methodology_version,
        administrator=administrator,
        provider_id=provider_id,
        delivery_basis=delivery_basis,
        delivery_period=delivery_period,
        location=location,
        grade=grade,
        basis_benchmark_id=basis_benchmark_id,
        assessment_window=assessment_window,
        low=low,  # type: ignore[arg-type]
        high=high,  # type: ignore[arg-type]
        observed_at=observed_at,
        published_at=published_at,
        available_at=available_at,
        revised_at=revised_at,
        metadata=metadata if metadata is not None else {},
    )


def is_official_assessment(observation: BenchmarkObservation) -> bool:
    """Return ``True`` when the benchmark observation is officially published and final/corrected."""
    if not isinstance(observation, BenchmarkObservation):
        raise TypeError("observation must be a BenchmarkObservation")
    return (
        observation.status in {ObservationStatus.FINAL, ObservationStatus.CORRECTED}
        and observation.publication_status in {
            PublicationStatus.PUBLISHED,
            PublicationStatus.CORRECTED,
            PublicationStatus.RESTATED,
        }
    )


def assessment_to_price_observation(observation: BenchmarkObservation) -> PriceObservation:
    """Convert a :class:`BenchmarkObservation` into a canonical :class:`PriceObservation`."""
    if not isinstance(observation, BenchmarkObservation):
        raise TypeError("observation must be a BenchmarkObservation")
    ref = ObservableReference(
        observable_id=ObservableId(f"BENCHMARK.{observation.benchmark_id}"),
        provider_id=str(observation.provider_id) if observation.provider_id is not None else None,
        benchmark_id=str(observation.benchmark_id),
        unit=observation.quotation_unit,
        currency=observation.currency,
        version=observation.methodology_version,
    )
    price_type = (
        PriceType.DIFFERENTIAL
        if observation.assessment_type is BenchmarkAssessmentType.DIFFERENTIAL
        else PriceType.ASSESSMENT
    )
    source_kind = (
        PriceSourceKind.DERIVED
        if observation.discovery_basis is AssessmentDiscoveryBasis.CALCULATED
        else PriceSourceKind.EXTERNAL_ASSESSMENT
    )
    origin = (
        ObservationOrigin.CALCULATED
        if observation.discovery_basis is AssessmentDiscoveryBasis.CALCULATED
        else ObservationOrigin.ASSESSED
    )
    return PriceObservation(
        observable_reference=ref,
        amount=observation.value,
        currency=observation.currency,
        quotation_unit=observation.quotation_unit,
        price_type=price_type,
        source_kind=source_kind,
        origin=origin,
        status=observation.status,
        observation_date=observation.reference_date,
        published_at=observation.published_at,
        available_at=observation.available_at,
        revised_at=observation.revised_at,
        delivery_period=observation.delivery_period if isinstance(observation.delivery_period, DeliveryPeriod) else None,
        methodology_reference=observation.methodology_version,
        metadata=dict(observation.metadata),
    )

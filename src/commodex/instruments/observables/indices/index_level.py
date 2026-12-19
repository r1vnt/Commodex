"""Core index level constructors and provider-observed provenance guards (Section 10.2)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    IndexCategory,
    IndexCurrencyTreatment,
    IndexDefinition,
    IndexObservation,
    IndexOriginKind,
    IndexReturnType,
    IndexRevisionInfo,
)

__all__ = (
    "IndexObservation",
    "create_index_level",
    "create_provider_observed_index_level",
    "create_internally_calculated_index_level",
    "ensure_provider_observed_index",
)


def create_index_level(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    category: IndexCategory | str = IndexCategory.PRICE,
    return_type: IndexReturnType | str = IndexReturnType.LEVEL,
    base_period: str | None = None,
    base_value: Decimal | int | str | None = None,
    published_at: datetime | None = None,
    currency: str | None = None,
    currency_treatment: IndexCurrencyTreatment | str = IndexCurrencyTreatment.UNHEDGED,
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED,
    origin_kind: IndexOriginKind | str = IndexOriginKind.PROVIDER_OBSERVED,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    revision_info: IndexRevisionInfo | None = None,
    provider_id: str | None = None,
    administrator: str | None = None,
    sector: str | None = None,
    region: str | None = None,
    unit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    definition: IndexDefinition | None = None,
) -> IndexObservation:
    """Create an :class:`IndexObservation`, optionally inheriting defaults from an :class:`IndexDefinition`."""
    if definition is not None:
        if not isinstance(definition, IndexDefinition):
            raise TypeError("definition must be an IndexDefinition or None")
        base_period = base_period or definition.base_period
        base_value = base_value if base_value is not None else definition.base_value
        currency = currency or definition.currency
        provider_id = provider_id or definition.provider_id
        administrator = administrator or definition.administrator
        sector = sector or definition.sector
        region = region or definition.region
    return IndexObservation(
        index_id=index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,  # type: ignore[arg-type]
        category=category,
        return_type=return_type,
        base_period=base_period,
        base_value=base_value,  # type: ignore[arg-type]
        published_at=published_at,
        currency=currency,
        currency_treatment=currency_treatment,
        origin=origin,
        origin_kind=origin_kind,
        status=status,
        revision_info=revision_info if revision_info is not None else IndexRevisionInfo(),
        provider_id=provider_id,
        administrator=administrator,
        sector=sector,
        region=region,
        unit=unit,
        metadata=metadata if metadata is not None else {},
    )


def create_provider_observed_index_level(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    provider_id: str,
    **kwargs: Any,
) -> IndexObservation:
    """Create an externally supplied provider-observed :class:`IndexObservation`."""
    kwargs.pop("origin", None)
    kwargs.pop("origin_kind", None)
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        provider_id=provider_id,
        origin=ObservationOrigin.OBSERVED,
        origin_kind=IndexOriginKind.PROVIDER_OBSERVED,
        **kwargs,
    )


def create_internally_calculated_index_level(
    index_id: str,
    *,
    methodology_version: str,
    reference_date: date,
    level: Decimal | int | str,
    **kwargs: Any,
) -> IndexObservation:
    """Create an explicitly internally calculated :class:`IndexObservation`."""
    kwargs.pop("origin", None)
    kwargs.pop("origin_kind", None)
    return create_index_level(
        index_id,
        methodology_version=methodology_version,
        reference_date=reference_date,
        level=level,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=IndexOriginKind.INTERNALLY_CALCULATED,
        **kwargs,
    )


def ensure_provider_observed_index(observation: IndexObservation) -> IndexObservation:
    """Guard ensuring an index observation is genuinely provider-observed rather than internally calculated/rebased."""
    if not isinstance(observation, IndexObservation):
        raise TypeError("observation must be an IndexObservation")
    if not observation.is_provider_observed:
        raise ValueError(
            f"Index observation {observation.index_id!r} on {observation.reference_date} has "
            f"origin_kind={observation.origin_kind.value!r} and cannot substitute for a provider-observed level"
        )
    return observation

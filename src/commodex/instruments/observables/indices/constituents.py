"""Index constituent metadata and strict non-reconstruction guard (Section 10.2).

An externally observed index supplied by a provider must NOT be silently reconstructed
using an assumed methodology merely because constituent prices are available.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from ....core.conventions.types import EffectivePeriod
from ..enums import ObservationOrigin
from .types import (
    IndexCategory,
    IndexConstituent,
    IndexConstituentSchedule,
    IndexCurrencyTreatment,
    IndexDefinition,
    IndexObservation,
    IndexOriginKind,
    IndexReturnType,
)

__all__ = (
    "IndexConstituent",
    "IndexConstituentSchedule",
    "create_constituent_schedule",
    "constituent_weight_map",
    "calculate_internal_weighted_index",
)


def create_constituent_schedule(
    index_id: str,
    *,
    effective_period: EffectivePeriod,
    constituents: Sequence[IndexConstituent],
    methodology_version: str | None = None,
) -> IndexConstituentSchedule:
    """Create an immutable :class:`IndexConstituentSchedule`."""
    return IndexConstituentSchedule(
        index_id=index_id,
        effective_period=effective_period,
        constituents=tuple(constituents),
        methodology_version=methodology_version,
    )


def constituent_weight_map(schedule: IndexConstituentSchedule) -> dict[str, Decimal]:
    """Return a mapping of ``constituent_id -> exact Decimal weight``."""
    if not isinstance(schedule, IndexConstituentSchedule):
        raise TypeError("schedule must be an IndexConstituentSchedule")
    return {c.constituent_id: c.weight for c in schedule.constituents}


def calculate_internal_weighted_index(
    definition: IndexDefinition,
    schedule: IndexConstituentSchedule,
    *,
    reference_date: date,
    constituent_values: Mapping[str, Decimal],
    divisor: Decimal = Decimal("1"),
) -> IndexObservation:
    """Compute an explicitly INTERNAL index level from constituent values.

    Refuses to compute if ``definition.origin_kind`` is ``PROVIDER_OBSERVED`` so that
    an externally observed provider index is never silently reconstructed from constituents.
    """
    if not isinstance(definition, IndexDefinition):
        raise TypeError("definition must be an IndexDefinition")
    if not isinstance(schedule, IndexConstituentSchedule):
        raise TypeError("schedule must be an IndexConstituentSchedule")
    if definition.origin_kind is IndexOriginKind.PROVIDER_OBSERVED:
        raise ValueError(
            f"Refusing to reconstruct provider-observed index {definition.index_id!r} from "
            "constituents: register an INTERNALLY_CALCULATED IndexDefinition explicitly"
        )
    if schedule.index_id != definition.index_id:
        raise ValueError(
            f"Constituent schedule index_id ({schedule.index_id!r}) != definition index_id ({definition.index_id!r})"
        )
    if isinstance(divisor, (bool, float)) or not isinstance(divisor, Decimal) or not divisor.is_finite() or divisor <= 0:
        raise ValueError("divisor must be a positive finite Decimal")

    missing = [c.constituent_id for c in schedule.constituents if c.constituent_id not in constituent_values]
    if missing:
        raise ValueError(f"Missing constituent values for internal index calculation: {missing}")

    weighted_sum = Decimal("0")
    for c in schedule.constituents:
        val = constituent_values[c.constituent_id]
        if isinstance(val, (bool, float)) or not isinstance(val, Decimal) or not val.is_finite():
            raise TypeError(f"Constituent value for {c.constituent_id!r} must be a finite Decimal")
        weighted_sum += c.weight * val

    level = weighted_sum / divisor
    return IndexObservation(
        index_id=definition.index_id,
        methodology_version=definition.methodology_version,
        reference_date=reference_date,
        level=level,
        category=definition.category if isinstance(definition.category, IndexCategory) else IndexCategory(definition.category),
        return_type=definition.return_type if isinstance(definition.return_type, IndexReturnType) else IndexReturnType(definition.return_type),
        base_period=definition.base_period,
        base_value=definition.base_value,
        currency=definition.currency,
        currency_treatment=(
            definition.currency_treatment
            if isinstance(definition.currency_treatment, IndexCurrencyTreatment)
            else IndexCurrencyTreatment(definition.currency_treatment)
        ),
        origin=ObservationOrigin.CALCULATED,
        origin_kind=IndexOriginKind.INTERNALLY_CALCULATED,
        provider_id=definition.provider_id,
        administrator=definition.administrator,
        sector=definition.sector,
        region=definition.region,
        metadata={"divisor": str(divisor), "constituent_count": len(schedule.constituents)},
    )

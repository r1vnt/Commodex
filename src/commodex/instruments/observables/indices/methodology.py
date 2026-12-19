"""Index methodology versioning and change-detection helpers (Section 10.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ....core.conventions.types import EffectivePeriod
from .types import IndexMethodology, IndexReturnType, IndexWeightingMethod

__all__ = (
    "IndexMethodology",
    "create_index_methodology",
    "is_index_methodology_effective",
    "index_methodology_changed",
)


def create_index_methodology(
    methodology_id: str,
    *,
    version: str,
    administrator: str | None = None,
    return_type: IndexReturnType | str = IndexReturnType.LEVEL,
    weighting_method: IndexWeightingMethod | str = IndexWeightingMethod.CUSTOM,
    base_period: str | None = None,
    base_value: Decimal | int | str | None = None,
    rebalance_frequency: str | None = None,
    roll_schedule_reference: str | None = None,
    collateral_rate_reference: str | None = None,
    effective_period: EffectivePeriod | None = None,
    notes: str = "",
) -> IndexMethodology:
    """Create an immutable versioned :class:`IndexMethodology`."""
    return IndexMethodology(
        methodology_id=methodology_id,
        version=version,
        administrator=administrator,
        return_type=return_type,
        weighting_method=weighting_method,
        base_period=base_period,
        base_value=base_value,  # type: ignore[arg-type]
        rebalance_frequency=rebalance_frequency,
        roll_schedule_reference=roll_schedule_reference,
        collateral_rate_reference=collateral_rate_reference,
        effective_period=effective_period,
        notes=notes,
    )


def is_index_methodology_effective(methodology: IndexMethodology, as_of_date: date) -> bool:
    """Return ``True`` if ``methodology`` is effective on ``as_of_date``."""
    if not isinstance(methodology, IndexMethodology):
        raise TypeError("methodology must be an IndexMethodology")
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be an exact civil date")
    ep = methodology.effective_period
    if ep is None:
        return True
    if ep.start is not None and as_of_date < ep.start:
        return False
    if ep.end is not None and as_of_date > ep.end:
        return False
    return True


def index_methodology_changed(previous: IndexMethodology, current: IndexMethodology) -> bool:
    """Return ``True`` if methodology identity, version, return type, weighting, or base changed."""
    if not isinstance(previous, IndexMethodology) or not isinstance(current, IndexMethodology):
        raise TypeError("previous and current must be IndexMethodology instances")
    return (
        previous.methodology_id != current.methodology_id
        or previous.version != current.version
        or previous.return_type is not current.return_type
        or previous.weighting_method is not current.weighting_method
        or previous.base_period != current.base_period
        or previous.base_value != current.base_value
    )

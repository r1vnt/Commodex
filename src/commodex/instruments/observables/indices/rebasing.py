"""Audited exact-Decimal index rebasing helpers (Section 10.2)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from ..enums import ObservationOrigin
from .types import IndexObservation, IndexOriginKind, RebasedIndexObservation

__all__ = (
    "RebasedIndexObservation",
    "rebase_index_level",
    "rebase_index_series",
)

_ZERO = Decimal("0")


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite() or dec <= _ZERO:
        raise ValueError(f"{name} must be finite and positive")
    return dec


def rebase_index_level(
    observation: IndexObservation,
    *,
    anchor_date: date,
    anchor_level: Decimal | int | str,
    target_base_period: str,
    target_base_value: Decimal | int | str = Decimal("100"),
) -> RebasedIndexObservation:
    """Rebase ``observation`` onto ``target_base_period`` = ``target_base_value``.

    Marks the derived observation as ``IndexOriginKind.REBASED_DERIVED`` (never masquerading
    as an official provider-observed level on the new base) and records full provenance.
    """
    if not isinstance(observation, IndexObservation):
        raise TypeError("observation must be an IndexObservation")
    if type(anchor_date) is not date:
        raise TypeError("anchor_date must be an exact civil date")
    anchor_d = _positive_decimal(anchor_level, "anchor_level")
    target_bv = _positive_decimal(target_base_value, "target_base_value")
    scale_factor = target_bv / anchor_d
    rebased_level = (observation.level / anchor_d) * target_bv

    rebased = IndexObservation(
        index_id=observation.index_id,
        methodology_version=observation.methodology_version,
        reference_date=observation.reference_date,
        level=rebased_level,
        category=observation.category,
        return_type=observation.return_type,
        base_period=target_base_period,
        base_value=target_bv,
        published_at=observation.published_at,
        currency=observation.currency,
        currency_treatment=observation.currency_treatment,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=IndexOriginKind.REBASED_DERIVED,
        status=observation.status,
        revision_info=observation.revision_info,
        provider_id=observation.provider_id,
        administrator=observation.administrator,
        sector=observation.sector,
        region=observation.region,
        unit=observation.unit,
        metadata={
            **dict(observation.metadata),
            "original_base_period": observation.base_period,
            "original_base_value": str(observation.base_value) if observation.base_value is not None else None,
            "original_level": str(observation.level),
            "rebased_anchor_date": anchor_date.isoformat(),
            "rebased_anchor_level": str(anchor_d),
        },
    )
    return RebasedIndexObservation(
        original_observation=observation,
        rebased_observation=rebased,
        anchor_date=anchor_date,
        anchor_level=anchor_d,
        target_base_period=target_base_period,
        target_base_value=target_bv,
        scale_factor=scale_factor,
    )


def rebase_index_series(
    observations: Sequence[IndexObservation],
    *,
    anchor_date: date,
    target_base_period: str | None = None,
    target_base_value: Decimal | int | str = Decimal("100"),
) -> tuple[RebasedIndexObservation, ...]:
    """Rebase a sequence of observations anchored to the observation on ``anchor_date``."""
    items = tuple(observations)
    if not items:
        return ()
    anchor_matches = [o for o in items if o.reference_date == anchor_date]
    if not anchor_matches:
        raise ValueError(f"No observation found on anchor_date {anchor_date} for rebasing")
    anchor = anchor_matches[0]
    base_label = target_base_period if target_base_period is not None else anchor_date.isoformat()
    return tuple(
        rebase_index_level(
            obs,
            anchor_date=anchor_date,
            anchor_level=anchor.level,
            target_base_period=base_label,
            target_base_value=target_base_value,
        )
        for obs in items
    )

"""Contractual fixing requirement definitions and generator (Section 30.4)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..schedules.base import BaseObservationSchedule
from ..types import ObservationKey
from .types import (
    _freeze_meta,
    _normalize_currency,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "FixingRequirement",
    "generate_fixing_requirements",
)

_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingRequirement:
    """Immutable single contractual fixing obligation tied to an observable and observation key."""

    requirement_id: str
    observable_reference: str
    observation_key: ObservationKey
    weight: Decimal = _ONE
    required_unit: str | None = None
    required_currency: str | None = None
    expected_available_at: datetime | None = None
    allowed_sources: tuple[str, ...] = ()
    is_provisional_allowed: bool = True
    contract_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if not isinstance(self.observation_key, ObservationKey):
            raise TypeError("observation_key must be an ObservationKey")
        object.__setattr__(self, "weight", _positive_decimal(self.weight, "weight"))
        object.__setattr__(self, "required_unit", _opt_text(self.required_unit, "required_unit"))
        object.__setattr__(self, "required_currency", _normalize_currency(self.required_currency, "required_currency"))
        object.__setattr__(self, "expected_available_at", _opt_utc(self.expected_available_at, "expected_available_at"))
        object.__setattr__(self, "allowed_sources", tuple(_text(s, "allowed_source") for s in self.allowed_sources))
        if not isinstance(self.is_provisional_allowed, bool):
            raise TypeError("is_provisional_allowed must be a bool")
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def generate_fixing_requirements(
    schedule_or_dates: BaseObservationSchedule | Sequence[date] | Sequence[ObservationKey],
    *,
    observable_reference: str | None = None,
    id_prefix: str = "FIX-REQ",
    weights: Sequence[Decimal | int | str] | None = None,
    required_unit: str | None = None,
    required_currency: str | None = None,
    allowed_sources: Sequence[str] = (),
    contract_reference: str | None = None,
) -> tuple[FixingRequirement, ...]:
    """Generate ordered :class:`FixingRequirement` tuples from a schedule, dates, or observation keys."""
    if isinstance(schedule_or_dates, BaseObservationSchedule):
        items = schedule_or_dates.to_scheduled_items()
        if weights is not None and len(weights) != len(items):
            raise ValueError(f"weights length ({len(weights)}) must match schedule length ({len(items)})")
        reqs: list[FixingRequirement] = []
        for idx, item in enumerate(items):
            w = weights[idx] if weights is not None else (item.weight if item.weight is not None else _ONE)
            reqs.append(
                FixingRequirement(
                    requirement_id=f"{id_prefix}-{idx + 1}",
                    observable_reference=observable_reference or item.observable_reference,
                    observation_key=item.observation_key,
                    weight=w,  # type: ignore[arg-type]
                    required_unit=required_unit or item.unit,
                    required_currency=required_currency or item.currency,
                    expected_available_at=item.expected_available_at,
                    allowed_sources=tuple(allowed_sources),
                    contract_reference=contract_reference,
                )
            )
        return tuple(reqs)

    if observable_reference is None:
        raise ValueError("observable_reference is required when passing raw dates or ObservationKeys")
    seq = tuple(schedule_or_dates)
    if not seq:
        raise ValueError("schedule_or_dates cannot be empty")
    if weights is not None and len(weights) != len(seq):
        raise ValueError(f"weights length ({len(weights)}) must match sequence length ({len(seq)})")

    out: list[FixingRequirement] = []
    for idx, elem in enumerate(seq):
        if isinstance(elem, ObservationKey):
            key = elem
        elif type(elem) is date:
            key = ObservationKey(observation_date=elem)
        else:
            raise TypeError("Elements must be ObservationKey or exact civil date instances")
        w = weights[idx] if weights is not None else _ONE
        out.append(
            FixingRequirement(
                requirement_id=f"{id_prefix}-{idx + 1}",
                observable_reference=observable_reference,
                observation_key=key,
                weight=w,  # type: ignore[arg-type]
                required_unit=required_unit,
                required_currency=required_currency,
                allowed_sources=tuple(allowed_sources),
                contract_reference=contract_reference,
            )
        )
    return tuple(out)

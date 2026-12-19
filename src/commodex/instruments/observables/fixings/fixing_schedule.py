"""Fixing schedule binding connecting observation schedules to weighted fixing requirements (Section 30)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..schedules.base import BaseObservationSchedule
from .fixing_requirement import FixingRequirement, generate_fixing_requirements

__all__ = (
    "FixingScheduleBinding",
    "build_fixing_schedule",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingScheduleBinding:
    """Immutable binding of an observation schedule to its ordered weighted fixing requirements."""

    fixing_schedule_id: str
    observable_reference: str
    requirements: tuple[FixingRequirement, ...]
    contract_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixing_schedule_id", _text(self.fixing_schedule_id, "fixing_schedule_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        reqs = tuple(self.requirements)
        if not reqs:
            raise ValueError("FixingScheduleBinding requires at least one FixingRequirement")
        for r in reqs:
            if not isinstance(r, FixingRequirement):
                raise TypeError("All requirements must be FixingRequirement instances")
        object.__setattr__(self, "requirements", reqs)

    @property
    def total_weight(self) -> Decimal:
        """Exact sum of contractual weights across all required fixings."""
        return sum((r.weight for r in self.requirements), _ZERO)

    @property
    def expected_count(self) -> int:
        return len(self.requirements)


def build_fixing_schedule(
    fixing_schedule_id: str,
    schedule: BaseObservationSchedule,
    *,
    weights: Sequence[Decimal | int | str] | None = None,
    required_unit: str | None = None,
    required_currency: str | None = None,
    allowed_sources: Sequence[str] = (),
    contract_reference: str | None = None,
) -> FixingScheduleBinding:
    """Build a :class:`FixingScheduleBinding` from any discrete/interval :class:`BaseObservationSchedule`."""
    reqs = generate_fixing_requirements(
        schedule,
        id_prefix=fixing_schedule_id,
        weights=weights,
        required_unit=required_unit,
        required_currency=required_currency,
        allowed_sources=allowed_sources,
        contract_reference=contract_reference,
    )
    return FixingScheduleBinding(
        fixing_schedule_id=fixing_schedule_id,
        observable_reference=schedule.observable_reference,
        requirements=reqs,
        contract_reference=contract_reference,
    )

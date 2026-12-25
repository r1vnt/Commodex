"""Delivery result of a resolution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ..delivery.handoff import DeliveryCase, DeliveryHandoff
from ..enums import DeliveryStage
from .diagnostics import ComponentStatus

__all__ = ["FuturesDeliveryResult"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesDeliveryResult:
    """The delivery cases visible at the cutoff, their stages then, and what they hand to Lifecycle and Cashflows."""

    status: ComponentStatus
    cases: tuple[DeliveryCase, ...] = ()
    stages: Mapping[str, DeliveryStage] = field(default_factory=lambda: MappingProxyType({}))
    handoff: DeliveryHandoff | None = None

    @property
    def open_obligations(self) -> tuple[str, ...]:
        done = (DeliveryStage.COMPLETED,)
        return tuple(oid for oid, stage in self.stages.items() if stage not in done)

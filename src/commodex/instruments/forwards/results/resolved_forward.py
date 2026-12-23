"""The section 22.2 resolution result.

:class:`ForwardResolution` is the full resolved forward: each component keeps
its own status, so the result can be partly determined. It is named
differently from the summary :class:`~commodex.instruments.forwards.base.ResolvedForward`
that single-step settlement already returns; :meth:`ForwardResolution.summary`
converts to that summary form.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ...cashflows.collections import CashFlowCollection
from ..base import ResolvedForward
from ..exposure.common import ForwardExposure
from ..types import InstrumentObligation
from .delivery_result import ForwardDeliveryResult, LifecycleResult
from .diagnostics import ComponentStatus, Diagnostic, Requirement, overall_status
from .pricing_result import ForwardPricingResult
from .quantity_result import (
    ForwardFlexibilityResult,
    ForwardPeriodResult,
    ForwardQuantityResult,
)
from .settlement_result import ForwardSettlementResult

COMPONENTS = ("periods", "flexibility", "quantities", "pricing", "delivery", "settlement", "lifecycle")


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardResolution:
    """Dated, observable-dependent obligations of one forward (or one structure leg).

    ``active`` is ``False`` when a contractual condition was confirmed not to
    hold, and ``None`` while the condition is still unconfirmed.
    """

    instrument_id: str
    source_version: str
    as_of: datetime
    periods: ForwardPeriodResult
    flexibility: ForwardFlexibilityResult
    quantities: ForwardQuantityResult
    pricing: ForwardPricingResult
    delivery: ForwardDeliveryResult
    settlement: ForwardSettlementResult
    lifecycle: LifecycleResult
    obligations: tuple[InstrumentObligation, ...]
    cashflows: CashFlowCollection
    exposures: tuple[ForwardExposure, ...]
    unresolved_requirements: tuple[Requirement, ...]
    diagnostics: tuple[Diagnostic, ...]
    leg_id: str | None = None
    active: bool | None = True
    payoff_references: tuple[tuple[str, object], ...] = ()
    contract: object = None

    @property
    def component_statuses(self) -> dict[str, ComponentStatus]:
        return {name: getattr(self, name).status for name in COMPONENTS}

    @property
    def status(self) -> ComponentStatus:
        if self.active is False:
            return ComponentStatus.INACTIVE
        return overall_status(self.component_statuses.values())

    @property
    def is_resolved(self) -> bool:
        return self.status in (ComponentStatus.RESOLVED, ComponentStatus.INACTIVE)

    def requirements_for(self, component: str) -> tuple[Requirement, ...]:
        return tuple(r for r in self.unresolved_requirements if r.component == component)

    def summary(self) -> ResolvedForward:
        """The summary form used by :func:`settle_forward` and the resolver protocol."""
        return ResolvedForward(
            instrument=self.contract.instrument, as_of=self.as_of, settlement_price=self.pricing.settlement_price,
            obligations=self.obligations, cashflows=self.cashflows.items,
            unresolved_requirements=tuple(r.requirement_id for r in self.unresolved_requirements),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedStructure:
    """Each leg resolved on its own; the structure is resolved only when every live leg is."""

    structure_id: str
    revision: int
    as_of: datetime
    legs: tuple[ForwardResolution, ...]
    diagnostics: tuple[Diagnostic, ...] = ()

    def leg(self, leg_id: str) -> ForwardResolution:
        for item in self.legs:
            if item.leg_id == leg_id:
                return item
        raise KeyError(leg_id)

    @property
    def status(self) -> ComponentStatus:
        return overall_status(leg.status for leg in self.legs)

    @property
    def obligations(self) -> tuple[InstrumentObligation, ...]:
        return tuple(o for leg in self.legs for o in leg.obligations)

    @property
    def cashflows(self) -> CashFlowCollection:
        return CashFlowCollection(items=tuple(c for leg in self.legs for c in leg.cashflows.items))

    @property
    def exposures(self) -> tuple[ForwardExposure, ...]:
        return tuple(e for leg in self.legs for e in leg.exposures)

    @property
    def unresolved_requirements(self) -> tuple[Requirement, ...]:
        return tuple(r for leg in self.legs for r in leg.unresolved_requirements)


__all__ = ["COMPONENTS", "ForwardResolution", "ResolvedStructure"]

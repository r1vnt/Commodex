"""The evaluated state of a listed future at a stated cutoff.

A :class:`ResolvedFuture` is what is known about one contract (and
optionally one account's holding in it) at ``as_of``. It is produced by
:mod:`..resolution`; it never changes the instrument it describes. An
instrument with no holding still resolves: its dates, listing status and
required prices exist whether or not anyone holds it.

Each component carries its own status, so a contract can have a resolved
settlement chain while its final price or delivery is still unresolved.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING

from ....core.calendar.lifecycle.types import ContractEvent
from ...cashflows.base import CashFlow
from ...lifecycle.delivery.types import DeliveryObligationState
from ..base import FuturesHolding
from ..enums import HoldingStatus, ListingStatus
from ..exceptions import FuturesValidationError
from ..expiry.outcomes import AccountExpiry
from ..exposure.contracts import FuturesExposure
from ..positions.limits import LimitReport
from ..requirements import FuturesRequirement
from .delivery_result import FuturesDeliveryResult
from .diagnostics import ComponentStatus, Diagnostic, Severity
from .settlement_result import MarginResult, SettlementChainResult

if TYPE_CHECKING:  # the resolution package imports this module
    from ..resolution.reconciliation import ReconciliationResult

__all__ = ["ResolvedFuture"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedFuture:
    instrument_id: str
    source_version: int | str
    as_of: datetime  # the point in time evaluated
    known_at: datetime  # the knowledge cutoff

    listing_status: ListingStatus
    holding: FuturesHolding | None
    settlement: SettlementChainResult
    margin: MarginResult | None
    expiry: AccountExpiry | None
    delivery: FuturesDeliveryResult | None

    limits: LimitReport | None = None
    reconciliation: ReconciliationResult | None = None

    lifecycle_events: tuple[ContractEvent, ...] = ()
    obligations: tuple[DeliveryObligationState, ...] = ()
    cashflows: tuple[CashFlow, ...] = ()
    exposures: tuple[FuturesExposure, ...] = ()

    components: Mapping[str, ComponentStatus] = field(default_factory=lambda: MappingProxyType({}))
    unresolved_requirements: tuple[FuturesRequirement, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    def __post_init__(self):
        for name in ("as_of", "known_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise FuturesValidationError(f"{name} must be a timezone-aware datetime")
        object.__setattr__(self, "listing_status", ListingStatus(self.listing_status))
        if self.holding is not None and str(self.holding.instrument.instrument_id) != self.instrument_id:
            raise FuturesValidationError("The holding is in a different contract")
        object.__setattr__(self, "components", MappingProxyType(dict(self.components)))

    @property
    def is_resolved(self) -> bool:
        """True when no component is unresolved and no requirement is outstanding."""
        return not self.unresolved_requirements and all(
            s is not ComponentStatus.UNRESOLVED for s in self.components.values())

    @property
    def holding_status(self) -> HoldingStatus | None:
        return self.holding.status if self.holding is not None else None

    def diagnostics_for(self, step: str) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.step == step)

    @property
    def unresolved_diagnostics(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity is Severity.UNRESOLVED)

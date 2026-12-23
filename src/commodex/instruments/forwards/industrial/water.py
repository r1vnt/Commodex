"""Water forwards: contractually scheduled future water supply.

Water is always physically delivered against a supply schedule, at a named
delivery point and usually under an entitlement or allocation. Externally
imposed restrictions (drought or regulatory curtailment) are supplied as
:class:`WaterRestriction` records; :meth:`WaterForward.period_obligations`
reduces each period's scheduled volume by the strictest restriction that
applies, and keeps the scheduled volume alongside.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...specifications.identifiers import _text
from ..commodity import fraction, is_mass, is_volume
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["WaterForward", "WaterObligation", "WaterRestriction"]


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterRestriction:
    """Over ``[start, end)`` only ``allowed_fraction`` of the scheduled volume may be supplied."""

    restriction_id: str
    start: date
    end: date
    allowed_fraction: Decimal
    authority_reference: str

    def __post_init__(self):
        object.__setattr__(self, "restriction_id", _text(self.restriction_id, "restriction_id"))
        if not isinstance(self.start, date) or not isinstance(self.end, date) or self.end <= self.start:
            raise ForwardValidationError("A restriction needs dates with end after start")
        object.__setattr__(self, "allowed_fraction", fraction(self.allowed_fraction, "allowed fraction"))
        object.__setattr__(self, "authority_reference", _text(self.authority_reference, "authority reference"))


@dataclass(frozen=True, slots=True)
class WaterObligation:
    label: str
    scheduled: QuantityAmount
    deliverable: QuantityAmount
    restrictions: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterForward(IndustrialForward):
    delivery_point: str
    entitlement_reference: str | None = None

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        self.require_physical("Water supply")
        object.__setattr__(self, "delivery_point", _text(self.delivery_point, "delivery point"))
        if self.entitlement_reference is not None:
            object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement"))
        if self.supply is None:
            raise ForwardValidationError("Water supply needs a supply schedule")
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a volume or mass")

    def period_obligations(self, restrictions: Iterable[WaterRestriction] = ()) -> tuple[WaterObligation, ...]:
        restrictions = tuple(restrictions)
        if any(not isinstance(r, WaterRestriction) for r in restrictions):
            raise ForwardValidationError("Expected water restrictions")
        result = []
        for entry in self.supply.schedule.entries:
            applying = [r for r in restrictions if r.start < entry.end and entry.start < r.end]
            allowed = min((r.allowed_fraction for r in applying), default=Decimal(1))
            result.append(WaterObligation(entry.label, entry.amount, entry.amount.scaled(allowed),
                                          tuple(r.restriction_id for r in applying)))
        return tuple(result)

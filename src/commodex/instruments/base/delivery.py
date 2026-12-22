"""Shared commercial delivery terms and location roles for every physical instrument family.

These were first written for Spot. They depend only on core delivery
conventions and base references, so Spot, Forwards and later families share
them instead of depending on one another's concrete instrument classes.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from enum import StrEnum

from ...core.conventions.delivery import (
    DeliveryDocumentationConvention,
    IncotermConvention,
    IncotermResponsibilities,
    RiskTransferConvention,
    TitleTransferConvention,
)
from ..specifications.delivery.enums import DeliveryPointType
from ..specifications.identifiers import _text
from .exceptions import InstrumentValidationError
from .references import LocationReference
from .types import PartyReference

__all__ = [
    "AdditionalLocationType",
    "CommercialDeliveryTerms",
    "DeliveryLocations",
    "DeliveryPointType",
    "IncotermTerms",
    "LocationReference",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class IncotermTerms:
    code: str
    version: str
    named_place: str
    responsibilities: IncotermResponsibilities
    exceptions: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.responsibilities, IncotermResponsibilities):
            raise InstrumentValidationError("Explicit Incoterm responsibilities are required")
        _text(self.responsibilities.risk_transfer_point, "risk transfer point")
        if isinstance(self.exceptions, str):
            raise TypeError("Supply individual agreed exceptions")
        object.__setattr__(self, "exceptions", tuple(_text(v, "exception") for v in self.exceptions))
        object.__setattr__(self, "code", self.convention.term.value)

    @property
    def convention(self) -> IncotermConvention:
        return IncotermConvention(
            term=_text(self.code, "code").upper(), version=_text(self.version, "version"),
            named_place=self.named_place, responsibilities=self.responsibilities,
            parameters={"agreed_exceptions": self.exceptions},
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CommercialDeliveryTerms:
    """Who delivers, receives, holds, insures and pays; title, risk and document rules."""

    deliverer: PartyReference
    recipient: PartyReference
    possession_holder: PartyReference | None = None
    insurance_party: PartyReference | None = None
    payer: PartyReference | None = None
    payment_condition: str | None = None
    costs: tuple[tuple[str, PartyReference], ...] = ()
    incoterm: IncotermTerms | None = None
    title: TitleTransferConvention | None = None
    risk: RiskTransferConvention | None = None
    documentation: DeliveryDocumentationConvention | None = None
    nomination_reference: str | None = None

    def __post_init__(self):
        for name, cls in (
            ("deliverer", PartyReference), ("recipient", PartyReference),
            ("possession_holder", PartyReference), ("insurance_party", PartyReference),
            ("payer", PartyReference), ("incoterm", IncotermTerms),
            ("title", TitleTransferConvention), ("risk", RiskTransferConvention),
            ("documentation", DeliveryDocumentationConvention),
        ):
            value = getattr(self, name)
            if value is None and name not in ("deliverer", "recipient"):
                continue
            if not isinstance(value, cls):
                raise InstrumentValidationError(f"Invalid {name}")
        for name in ("payment_condition", "nomination_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        costs = tuple((_text(key, "cost"), party) for key, party in self.costs)
        if len(dict(costs)) != len(costs) or any(not isinstance(p, PartyReference) for _, p in costs):
            raise InstrumentValidationError("Expected distinct cost allocations to named parties")
        object.__setattr__(self, "costs", costs)


class AdditionalLocationType(StrEnum):
    GAS_ENTRY = "gas_entry"
    GAS_EXIT = "gas_exit"
    MINE = "mine"
    MILL = "mill"
    SILO = "silo"
    PROCESSING_PLANT = "processing_plant"
    OFFSHORE_LOADING = "offshore_loading"


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryLocations:
    """Independent location roles. LocationReference also accepts custom location types."""

    commercial: LocationReference
    geography: LocationReference | None = None
    benchmark: LocationReference | None = None
    facility: LocationReference | None = None

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if value is None and field.name != "commercial":
                continue
            if not isinstance(value, LocationReference):
                raise TypeError(f"Expected a location reference for {field.name}")

"""Explicit commercial allocations, independent of title and payment conditions."""

from dataclasses import dataclass

from ....core.conventions.delivery import (
    DeliveryDocumentationConvention, IncotermConvention, IncotermResponsibilities,
    RiskTransferConvention, TitleTransferConvention,
)
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from ..references import PartyReference


@dataclass(frozen=True, slots=True, kw_only=True)
class IncotermTerms:
    code: str
    version: str
    named_place: str
    responsibilities: IncotermResponsibilities
    exceptions: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.responsibilities, IncotermResponsibilities):
            raise SpotValidationError("Explicit Incoterm responsibilities are required")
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
                raise SpotValidationError(f"Invalid {name}")
        for name in ("payment_condition", "nomination_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        costs = tuple((_text(key, "cost"), party) for key, party in self.costs)
        if len(dict(costs)) != len(costs) or any(not isinstance(p, PartyReference) for _, p in costs):
            raise SpotValidationError("Expected distinct cost allocations to named parties")
        object.__setattr__(self, "costs", costs)

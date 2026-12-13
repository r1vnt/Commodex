"""Commercial delivery terms referencing Core Incoterms and bilateral delivery conventions."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.delivery import (
    BilateralDeliveryTerms,
    DeliveryLocation,
    Incoterm2020,
    IncotermConvention,
    PhysicalDeliveryMechanism,
    RiskTransferTrigger,
    TitleTransferTrigger,
)
from ..identifiers import _text

__all__ = [
    "ContractualDeliveryTerms",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class ContractualDeliveryTerms:
    """Declarative contractual delivery basis (Incoterm or bilateral terms + named location).

    Never infers ownership transfer or payment terms solely from an Incoterm; title
    and risk transfer triggers are supplied explicitly.
    """

    named_location: DeliveryLocation | str
    incoterm: Incoterm2020 | str | None = None
    incoterm_version: str = "2020"
    incoterm_convention: IncotermConvention | None = None
    bilateral_terms: BilateralDeliveryTerms | None = None
    delivery_mechanism: PhysicalDeliveryMechanism | str | None = None
    title_transfer_trigger: TitleTransferTrigger | str | None = None
    risk_transfer_trigger: RiskTransferTrigger | str | None = None
    optional_delivery_permitted: bool = False
    delivery_calendar_id: str | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.named_location, str):
            object.__setattr__(self, "named_location", _text(self.named_location, "named_location"))
        elif not isinstance(self.named_location, DeliveryLocation):
            raise TypeError("named_location must be a DeliveryLocation or non-empty string")

        if self.incoterm is not None:
            object.__setattr__(self, "incoterm", Incoterm2020(self.incoterm))
        object.__setattr__(self, "incoterm_version", _text(self.incoterm_version, "incoterm_version"))
        if self.incoterm_convention is not None and not isinstance(self.incoterm_convention, IncotermConvention):
            raise TypeError("incoterm_convention must be an IncotermConvention")
        if self.bilateral_terms is not None and not isinstance(self.bilateral_terms, BilateralDeliveryTerms):
            raise TypeError("bilateral_terms must be a BilateralDeliveryTerms")
        if self.incoterm is not None and self.incoterm_convention is not None:
            if self.incoterm_convention.term != self.incoterm:
                raise ValueError("incoterm conflicts with incoterm_convention.term")
        if self.delivery_mechanism is not None:
            object.__setattr__(self, "delivery_mechanism", PhysicalDeliveryMechanism(self.delivery_mechanism))
        if self.title_transfer_trigger is not None:
            object.__setattr__(self, "title_transfer_trigger", TitleTransferTrigger(self.title_transfer_trigger))
        if self.risk_transfer_trigger is not None:
            object.__setattr__(self, "risk_transfer_trigger", RiskTransferTrigger(self.risk_transfer_trigger))
        if type(self.optional_delivery_permitted) is not bool:
            raise TypeError("optional_delivery_permitted must be bool")
        object.__setattr__(self, "delivery_calendar_id", _opt_text(self.delivery_calendar_id, "delivery_calendar_id"))
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))

    @property
    def location_id(self) -> str:
        if isinstance(self.named_location, DeliveryLocation):
            return self.named_location.location_id
        return self.named_location

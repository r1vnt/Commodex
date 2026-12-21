"""Custody and ownership terms independent of quotation and physical form."""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ....core.units.assays.metals.precious_metals import BullionAssay
from ...specifications.identifiers import _text
from ..enums import DeliveryMechanism
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..pricing import PriceFixing, differential_price
from .common import MetalMass, MetalSpot, positive


class BullionAccount(StrEnum):
    ALLOCATED = "allocated"
    UNALLOCATED = "unallocated"


@dataclass(frozen=True, slots=True, kw_only=True)
class BullionBar:
    bar_id: str
    gross_weight: MetalMass
    assay: BullionAssay

    def __post_init__(self):
        object.__setattr__(self, "bar_id", _text(self.bar_id, "bar identity"))
        if not isinstance(self.assay, BullionAssay) or not isinstance(self.gross_weight, MetalMass):
            raise SpotValidationError("Expected bar weight and bullion assay")

    def fine_weight(self, unit="troy_ounce"):
        """Contained fine mass before any refinery payability adjustment."""
        return self.assay.gross_to_fine(self.gross_weight.quantity).to(unit)


def bullion_premium(reference: PriceFixing, premium, *, currency, quotation_unit):
    """A per-unit premium over an externally supplied metal fixing."""
    return differential_price(reference, positive(premium, "premium"),
                              currency=currency, quotation_unit=quotation_unit)


@dataclass(frozen=True, slots=True, kw_only=True)
class PreciousMetalSpot(MetalSpot):
    metal: str
    account_type: BullionAccount
    account_reference: str | None = None
    bars: tuple[BullionBar, ...] = ()

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "metal", _text(self.metal, "metal"))
        object.__setattr__(self, "account_type", BullionAccount(self.account_type))
        if self.account_reference is not None:
            object.__setattr__(self, "account_reference", _text(self.account_reference, "account"))
        bars = tuple(self.bars)
        if any(not isinstance(bar, BullionBar) or bar.assay.primary_metal != self.metal for bar in bars):
            raise SpotValidationError("Bar metal differs from the contract")
        if len({bar.bar_id for bar in bars}) != len(bars):
            raise SpotValidationError("Duplicate bar identity")
        object.__setattr__(self, "bars", bars)
        if self.account_type == BullionAccount.UNALLOCATED and (bars or not self.account_reference):
            raise SpotValidationError("Unallocated claims require an account and exclude specific bars")
        for mechanism in (self.instrument.delivery_terms.delivery_mechanism,
                          self.instrument.settlement_terms.delivery_mechanism):
            if mechanism:
                self._check_method(mechanism)

    def _check_method(self, mechanism):
        if self.account_type == BullionAccount.UNALLOCATED:
            if mechanism not in (DeliveryMechanism.UNALLOCATED_BULLION, "vault_or_account_transfer"):
                raise SpotValidationError("Account claims require an unallocated transfer")
        elif mechanism == DeliveryMechanism.UNALLOCATED_BULLION:
            raise SpotValidationError("Allocated metal cannot settle as an unallocated claim")

    def delivery_obligation(self, *, locations, mechanism, **terms):
        self._check_method(mechanism)
        plan = MetalSpot.delivery_obligation(self, locations=locations, mechanism=mechanism, **terms)
        metadata = plan.state.metadata
        attributes = {
            **metadata.attributes, "bullion_account_type": self.account_type.value,
            "bullion_account_reference": self.account_reference, "metal": self.metal,
            "bar_ids": tuple(bar.bar_id for bar in self.bars),
        }
        state = replace(plan.state, metadata=replace(metadata, attributes=attributes))
        return replace(plan, state=state)

    def fine_weight(self, unit="troy_ounce"):
        if not self.bars:
            raise MissingSpotInputError("No identified bars for a fine-weight calculation")
        return Q_(sum((bar.fine_weight(unit).magnitude for bar in self.bars), Decimal(0)), unit)

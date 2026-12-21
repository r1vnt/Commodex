"""Immutable allocations of externally awarded lots, in supplied order."""

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..base import SpotProduct, SpotTrade
from ..contracts import AuctionResult, BilateralTerms, SpotContract, TenderAward, fixed_price
from ..contracts.commodity import references
from ..enums import TradeDirection
from ..exceptions import SpotValidationError
from ..identifiers import TradeId
from ..references import PartyReference
from ..terms import QuantityTerms


@dataclass(frozen=True, slots=True, kw_only=True)
class AwardAllocation:
    """One successful allocation. Use an existing awarded contract for bespoke terms."""

    trade_id: TradeId
    contract: SpotContract
    requested_quantity: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        if not isinstance(self.contract, SpotContract) or self.contract.award is None:
            raise SpotValidationError("Supply an awarded contract")
        if self.requested_quantity is not None:
            requested = _exact_decimal(self.requested_quantity, "requested quantity")
            if requested < self.contract.award.quantity:
                raise SpotValidationError("Award exceeds requested quantity")
            object.__setattr__(self, "requested_quantity", requested)

    @property
    def is_partial(self) -> bool | None:
        """Unknown when the source only reports the successful allocation."""
        if self.requested_quantity is None:
            return None
        return self.contract.award.quantity < self.requested_quantity

    @classmethod
    def from_product(cls, *, product: SpotProduct, award: AuctionResult | TenderAward, trade_id,
                     parties: BilateralTerms, contract_id, trade_date, delivery_terms, settlement_terms,
                     requested_quantity=None, **contract_terms):
        """Create a fixed-price contract for the exact award without changing the product."""
        if not isinstance(product, SpotProduct) or not isinstance(award, (AuctionResult, TenderAward)):
            raise TypeError("Expected a spot product and an auction or tender award")
        instrument = product.create_instrument(
            instrument_id=award.instrument.instrument_id, contract_id=contract_id,
            version=award.instrument.version or "1", trade_date=trade_date,
            quantity_terms=QuantityTerms(quantity=award.quantity, unit=award.unit, basis="fixed"),
            pricing_terms=fixed_price(award.price, currency=award.currency, quotation_unit=award.quotation_unit),
            delivery_terms=delivery_terms, settlement_terms=settlement_terms,
        )
        return cls(trade_id=trade_id, requested_quantity=requested_quantity, contract=SpotContract(
            instrument=instrument, parties=parties, award=award, **contract_terms))


@dataclass(frozen=True, slots=True, kw_only=True)
class AwardLot:
    """Lot size and award quantities share the supplied lot unit."""

    lot_id: str
    quantity: Decimal
    unit: str
    allocations: tuple[AwardAllocation, ...]
    clearing_price: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "lot_id", _text(self.lot_id, "lot"))
        object.__setattr__(self, "unit", _text(self.unit, "lot unit"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "lot quantity"))
        if self.clearing_price is not None:
            object.__setattr__(self, "clearing_price", _exact_decimal(self.clearing_price, "clearing price"))
        object.__setattr__(self, "allocations", tuple(self.allocations))
        if not self.allocations or not all(isinstance(a, AwardAllocation) for a in self.allocations):
            raise SpotValidationError("Expected at least one successful allocation")
        first = self.allocations[0].contract.instrument
        for allocation in self.allocations:
            instrument = allocation.contract.instrument
            award = allocation.contract.award
            if (award.unit != self.unit or award.currency != first.pricing_terms.currency
                    or award.quotation_unit != first.pricing_terms.quotation_unit
                    or instrument.specification != first.specification or instrument.commodity != first.commodity):
                raise SpotValidationError("Inconsistent product or quotation within a lot")
        if self.allocated_quantity > self.quantity:
            raise SpotValidationError("Awards exceed lot quantity")

    @property
    def allocated_quantity(self):
        return sum(a.contract.award.quantity for a in self.allocations)

    @property
    def remaining_quantity(self):
        return self.quantity - self.allocated_quantity


@dataclass(frozen=True, slots=True, kw_only=True)
class AwardBatch:
    """All trades are reported from the procuring or selling organiser's perspective."""

    organiser: PartyReference
    lots: tuple[AwardLot, ...]
    rule_references: tuple[str, ...] = ()

    def _validate_batch(self, direction: TradeDirection):
        object.__setattr__(self, "lots", tuple(self.lots))
        object.__setattr__(self, "rule_references", references(self.rule_references, "award rule"))
        if not isinstance(self.organiser, PartyReference) or not self.lots or not all(
            isinstance(lot, AwardLot) for lot in self.lots
        ):
            raise SpotValidationError("Expected an organiser and awarded lots")
        if len({lot.lot_id for lot in self.lots}) != len(self.lots):
            raise SpotValidationError("Duplicate lot identifier")
        seen = set()
        for allocation in self.allocations:
            contract = allocation.contract
            award = contract.award
            for key in (("award", award.award_id), ("trade", allocation.trade_id),
                        ("contract", contract.instrument.contract_id)):
                if key[1] is not None:
                    if key in seen:
                        raise SpotValidationError(f"Duplicate {key[0]} identifier")
                    seen.add(key)
            owner, winner = contract.parties.parties(direction)
            if owner.party_id != self.organiser.party_id or winner.party_id != award.winner.party_id:
                raise SpotValidationError("Award does not match the organiser and winning counterparty")

    @property
    def allocations(self):
        return tuple(item for lot in self.lots for item in lot.allocations)

    def _trades(self, direction: TradeDirection) -> tuple[SpotTrade, ...]:
        return tuple(item.contract.record_trade(trade_id=item.trade_id, direction=direction)
                     for item in self.allocations)

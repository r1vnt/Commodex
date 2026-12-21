"""Composition of commercial spot terms, external awards and Base contract references."""

from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal

from ....core.conventions.delivery.enums import ToleranceOptionHolder
from ...base.contract import ContractRevisionRecord, ContractStructureType, InstrumentContract, amend_contract
from ...cashflows.money import Money, _exact_decimal
from ...lifecycle.termination import TerminationState
from ...specifications.identifiers import _text
from ..base import SpotInstrument, SpotTrade
from ..generation import SpotGenerationMixin
from ..enums import ExecutionMethod, MarketType, SettlementMethod, SpotContractType, TradeDirection
from ..exceptions import (
    InvalidTransferReferenceError, IncompatibleCommodityGradeError, InvalidDeliveryWindowError,
    MissingSpotInputError, SpotValidationError,
)
from ..references import InstrumentReference
from .auction import AuctionResult
from .bilateral import BilateralTerms
from .certificate import CertificateTransfer
from .electronic import ElectronicTerms
from .exchange_traded import ExchangeTerms
from .negotiated import NegotiatedTerms
from .otc import OTCTerms
from .physical import PhysicalTerms
from .tender import TenderAward, TenderType
from .warehouse_receipt import WarehouseReceiptTransfer


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotContract(SpotGenerationMixin):
    """Commercial details bound to one instrument. Operational performance stays external."""

    instrument: SpotInstrument
    parties: BilateralTerms
    physical: PhysicalTerms | None = None
    otc: OTCTerms | None = None
    exchange: ExchangeTerms | None = None
    negotiated: NegotiatedTerms | None = None
    electronic: ElectronicTerms | None = None
    award: AuctionResult | TenderAward | None = None
    transfer: CertificateTransfer | WarehouseReceiptTransfer | None = None
    compensation: Money | None = None
    elected_quantity: Decimal | None = None
    elected_by: ToleranceOptionHolder | None = None
    version: str = "1"
    revisions: tuple[ContractRevisionRecord, ...] = ()

    def __post_init__(self):
        if not isinstance(self.instrument, SpotInstrument) or not isinstance(self.parties, BilateralTerms):
            raise SpotValidationError("Expected a spot instrument and contractual parties")
        for name, cls in (
            ("physical", PhysicalTerms), ("otc", OTCTerms), ("exchange", ExchangeTerms),
            ("negotiated", NegotiatedTerms), ("electronic", ElectronicTerms),
            ("award", (AuctionResult, TenderAward)), ("transfer", (CertificateTransfer, WarehouseReceiptTransfer)),
            ("compensation", Money),
        ):
            value = getattr(self, name)
            if value is not None and not isinstance(value, cls):
                raise SpotValidationError(f"Invalid {name} terms")
        object.__setattr__(self, "revisions", tuple(self.revisions))
        object.__setattr__(self, "version", _text(self.version, "contract version"))
        if not all(isinstance(r, ContractRevisionRecord) and r.contract_id == self.instrument.contract_id
                   for r in self.revisions):
            raise SpotValidationError("Incompatible contract history")
        instrument = self.instrument
        market = instrument.market_reference
        if market and market.market_type == MarketType.EXCHANGE and not self.exchange:
            raise SpotValidationError("Exchange contracts require venue and rulebook references")
        if market and market.market_type == MarketType.AUCTION and not isinstance(self.award, AuctionResult):
            raise SpotValidationError("Auction market contracts require a supplied auction result")
        if market and market.market_type == MarketType.TENDER and not isinstance(self.award, TenderAward):
            raise SpotValidationError("Tender market contracts require a supplied award")
        if self.exchange and (self.otc or (market and market.venue_id and self.exchange.venue_id != market.venue_id)):
            raise SpotValidationError("Conflicting venue or OTC terms")
        if market and ((market.market_type == MarketType.EXCHANGE and self.otc)
                       or (market.market_type == MarketType.OTC and self.exchange)):
            raise SpotValidationError("Market and contract terms conflict")
        self._validate_transfer()
        self._validate_quantity()
        if self.award:
            self._validate_award()

    def _validate_transfer(self):
        instrument = self.instrument
        method = instrument.settlement_terms.settlement_method
        if instrument.contract_type == SpotContractType.CERTIFICATE:
            if not isinstance(self.transfer, CertificateTransfer) or method != SettlementMethod.REGISTRY_TRANSFER:
                raise InvalidTransferReferenceError("Certificate contracts require registry transfer terms")
        elif instrument.contract_type == SpotContractType.WAREHOUSE_RECEIPT:
            if not isinstance(self.transfer, WarehouseReceiptTransfer) or method not in (
                SettlementMethod.TITLE_TRANSFER, SettlementMethod.WAREHOUSE_TRANSFER,
            ):
                raise InvalidTransferReferenceError("Warehouse contracts require title or warehouse transfer terms")
            location = instrument.delivery_terms.location_reference
            if location and location != self.transfer.warehouse:
                raise InvalidTransferReferenceError("Receipt warehouse differs from delivery point")
        elif self.transfer is not None:
            raise InvalidTransferReferenceError("Transfer and contract type conflict")

    def _validate_quantity(self):
        if self.elected_quantity is not None or self.elected_by is not None:
            if not self.physical or not self.physical.election_holder or self.elected_quantity is None:
                raise SpotValidationError("An election requires an authorised holder and a quantity")
            if self.elected_by != self.physical.election_holder:
                raise SpotValidationError("Unauthorised quantity election")
            object.__setattr__(self, "elected_by", self.physical.election_holder)
            object.__setattr__(self, "elected_quantity", _exact_decimal(self.elected_quantity, "elected quantity"))
            if self.elected_quantity <= 0:
                raise SpotValidationError("The elected quantity must be positive")
        if not self.physical:
            return
        if self.physical.limits.unit != self.instrument.get_quantity_definition().unit:
            raise SpotValidationError("Delivery limits must use the contract quantity unit")
        if self.quantity is not None:
            self.physical.validate_quantity(self.quantity)
        terms = self.instrument.delivery_terms
        for item in self.physical.instalments:
            if item.grade.commodity_id not in (None, self.instrument.commodity.commodity_id):
                raise IncompatibleCommodityGradeError("Grade does not apply to the contracted commodity")
            if ((terms.delivery_start and item.delivery_date < terms.delivery_start)
                    or (terms.delivery_end and item.delivery_date > terms.delivery_end)):
                raise InvalidDeliveryWindowError("Instalment outside the delivery window")
            if terms.grade_reference and terms.grade_reference != item.grade:
                raise IncompatibleCommodityGradeError("Instalment conflicts with the contractual grade")
            if terms.location_reference and terms.location_reference != item.location:
                raise SpotValidationError("Instalment conflicts with the contractual delivery point")

    def _validate_award(self):
        award = self.award
        ref = award.instrument
        instrument = self.instrument
        if (ref.instrument_id != instrument.instrument_id or ref.version not in (None, instrument.version)
                or ref.specification_reference not in (None, instrument.specification)):
            raise SpotValidationError("Award refers to another instrument or revision")
        winners = (self.parties.buyer, self.parties.seller)
        if isinstance(award, TenderAward):
            winners = (self.parties.seller,) if award.tender_type == TenderType.PROCUREMENT else (self.parties.buyer,)
        if award.winner.party_id not in {p.party_id for p in winners}:
            raise SpotValidationError("Award winner conflicts with the contractual parties")
        pricing = instrument.pricing_terms
        if (award.unit != instrument.get_quantity_definition().unit or award.currency != pricing.currency
                or award.quotation_unit != pricing.quotation_unit):
            raise SpotValidationError("Award units or currency do not match the contract")
        if pricing.fixed_price is not None and pricing.fixed_price != award.price:
            raise SpotValidationError("Award and contract prices differ")
        if self.quantity != award.quantity:
            raise SpotValidationError("Award and contract quantities differ")

    @property
    def quantity(self) -> Decimal | None:
        if self.elected_quantity is not None:
            return self.elected_quantity
        if self.physical and self.physical.election_holder:
            return None
        return self.instrument.get_quantity_definition().quantity

    def elect(self, quantity, *, by, instalments=None):
        if self.physical is None:
            raise SpotValidationError("Missing physical election terms")
        if self.elected_quantity is not None:
            raise SpotValidationError("Quantity has already been elected")
        terms = self.physical if instalments is None else replace(self.physical, instalments=instalments)
        return replace(self, physical=terms, elected_quantity=quantity, elected_by=by)

    def fulfilment(self, reports):
        if not self.physical or self.quantity is None:
            raise MissingSpotInputError("Supply the physical quantity and delivery plan")
        return self.physical.evaluate(
            self.instrument.commodity, reports,
            partial_permitted=self.instrument.delivery_terms.partial_delivery_permitted is True,
        )

    def record_trade(self, *, trade_id, direction: TradeDirection, execution_price=None) -> SpotTrade:
        """Construct a full execution record from supplied facts, without sending an order."""
        if self.quantity is None:
            raise MissingSpotInputError("Unresolved contract quantity")
        party, counterparty = self.parties.parties(direction)
        if self.award:
            method = ExecutionMethod.AUCTION if isinstance(self.award, AuctionResult) else ExecutionMethod.TENDER
            if execution_price is not None and _exact_decimal(execution_price) != self.award.price:
                raise SpotValidationError("Execution price conflicts with the award")
            execution_price = self.award.price
        elif self.electronic:
            method = ExecutionMethod.ELECTRONIC_PLATFORM
        elif self.exchange:
            method = ExecutionMethod.EXCHANGE
        else:
            method = ExecutionMethod.BILATERAL
        if execution_price is None:
            execution_price = self.instrument.pricing_terms.fixed_price
        return SpotTrade(
            trade_id=trade_id, instrument=self.instrument, party=party, counterparty=counterparty,
            quantity=self.quantity, direction=direction, execution_method=method, execution_price=execution_price,
            transaction_id=self.electronic.transaction_id if self.electronic else None,
        )

    def _contract_id(self):
        if self.instrument.contract_id is None:
            raise MissingSpotInputError("A contract ID is required for contract history")
        return self.instrument.contract_id

    def termination_state(self, *, obligations=()) -> TerminationState:
        """Start Lifecycle tracking with any outstanding Core obligations."""
        return TerminationState(instrument_id=self.instrument.instrument_id, contract_id=self._contract_id(),
                                obligations=tuple(obligations))

    def _contract_terms(self):
        """Preserve the commercial overlay when handing a contract to Base."""
        terms = self.instrument.get_terms()
        details = {
            name: asdict(value)
            for name in ("physical", "otc", "exchange", "negotiated", "electronic", "award", "transfer", "compensation")
            if (value := getattr(self, name)) is not None
        }
        details.update(
            buyer_id=str(self.parties.buyer.party_id), seller_id=str(self.parties.seller.party_id),
            elected_by=self.elected_by, elected_quantity=self.elected_quantity,
            price_determination_date=self.instrument.dates.price_determination_date,
        )
        if self.elected_quantity is not None:
            quantity = replace(terms.quantity_definition, quantity=self.elected_quantity, physical_quantity=None)
            terms = replace(terms, quantity_definition=quantity, quantity=replace(
                terms.quantity, quantity=self.elected_quantity, quantity_definition=quantity,
            ))
        return replace(terms, parameters={**terms.parameters, "spot_contract": details})

    def as_base_contract(self) -> InstrumentContract:
        instrument = self.instrument
        market = instrument.market_reference
        structure = ContractStructureType.BILATERAL_CONTRACT
        if self.exchange:
            structure = ContractStructureType.LISTED_INSTRUMENT
        elif instrument.contract_type == SpotContractType.PHYSICAL:
            structure = ContractStructureType.PHYSICAL_CONTRACT
        agreement = self.negotiated.agreement_reference if self.negotiated else None
        return InstrumentContract(
            contract_id=self._contract_id(), formation_date=instrument.trade_date,
            instrument_reference=InstrumentReference(instrument_id=instrument.instrument_id,
                specification_reference=instrument.specification, version=instrument.version),
            terms=self._contract_terms(), effective_date=instrument.dates.contract_effective_date,
            party_references=(self.parties.buyer, self.parties.seller), contract_structure=structure,
            market_type=market.market_type if market else (MarketType.EXCHANGE if self.exchange else MarketType.OTC),
            governing_agreement_reference=agreement, master_agreement=self.otc.master_agreement if self.otc else None,
            version=self.version, revisions=self.revisions,
        )

    def amend(self, *, new_version: str, effective_date: date, reason: str, recorded_at=None, **changes):
        """Return an immutable revision. Party changes go through Base novation."""
        if set(changes) - {"physical", "negotiated", "compensation", "instrument"}:
            raise SpotValidationError("Unsupported contract amendment")
        candidate = replace(self, **changes)
        if (candidate.instrument.instrument_id != self.instrument.instrument_id
                or candidate.instrument.contract_id != self.instrument.contract_id):
            raise SpotValidationError("Changed identity requires a replacement")
        amended = amend_contract(
            self.as_base_contract(), new_version=new_version, effective_date=effective_date, reason=reason,
            recorded_at=recorded_at, updated_terms=candidate._contract_terms(),
            changes={"fields": tuple(sorted(changes))},
        )
        return replace(candidate, version=amended.version, revisions=amended.revisions)

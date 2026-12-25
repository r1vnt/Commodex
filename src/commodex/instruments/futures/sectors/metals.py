"""Metals futures: base, precious, ferrous and ores, and battery metals.

Daily prompt contracts
----------------------
Base metals list a separate maturity for each prompt date (the generic
:class:`DailyPromptRules`). Three consequences are designed here:

* **Variation follows the product's terms.** A settled-to-market product
  pays variation daily through the settlement chain like any future. A
  collateralised-to-market product secures gains and losses as collateral
  and realises them only on the prompt date: :func:`prompt_variation` reads
  which applies, and :meth:`BaseMetalFuture.prompt_settlement` gives the
  amount realised on the prompt date for that treatment. Nothing here
  creates a variation payment; daily variation stays with the settlement
  chain and its single variation engine.
* **Positions are carried by spreads.** Moving a position from one prompt
  to another is a borrowing (buy the near prompt, sell the far) or a
  lending (sell the near, buy the far): :func:`carry_trades` books both
  legs as linked outright trades at prices that reproduce the carry spread
  exactly.
* **Prompt dates are separate maturities,** so offsets, limits and
  delivery all work per prompt date with the generic modules.

Brand lists, warehouse locations, fineness, bar tolerances and content
bases are configuration supplied by the user.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar

from ...base.references import BenchmarkReference
from ..base import FuturesInstrument, FuturesTrade
from ..delivery.eligibility import DeliverableSpec, deliverable_spec
from ..enums import (
    ContractVariant,
    DeliveryStyle,
    FinalPriceSource,
    MaturityType,
    TradeSide,
    VariationTreatment,
)
from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..metadata import InstrumentMetadata
from ..types import exact_decimal
from .common import SectorContract, names, text

__all__ = [
    "BarCheck",
    "BaseMetalFuture",
    "BatteryMetalFuture",
    "CarryDirection",
    "ContentBasis",
    "FerrousFuture",
    "PreciousMetalFuture",
    "PromptSettlement",
    "PromptVariation",
    "SpreadConvention",
    "carry_trades",
    "prompt_variation",
]


# -- daily prompts --------------------------------------------------------------

class PromptVariation(StrEnum):
    DAILY = "daily"  # variation paid each day through the settlement chain
    AT_PROMPT = "at_prompt"  # gains and losses secured as collateral, realised on the prompt date


def prompt_variation(instrument: FuturesInstrument) -> PromptVariation:
    """How a prompt contract's gains and losses are settled, read from its terms."""
    treatment = instrument.settlement_terms.variation
    return PromptVariation.DAILY if treatment is VariationTreatment.SETTLED_TO_MARKET else PromptVariation.AT_PROMPT


class CarryDirection(StrEnum):
    BORROWING = "borrowing"  # buy the near prompt, sell the far prompt
    LENDING = "lending"  # sell the near prompt, buy the far prompt


class SpreadConvention(StrEnum):
    FAR_MINUS_NEAR = "far_minus_near"
    NEAR_MINUS_FAR = "near_minus_far"


def _is_prompt(instrument: FuturesInstrument) -> bool:
    return instrument.maturity.maturity_type is MaturityType.DAILY_PROMPT


def carry_trades(*, carry_id: str, near: FuturesInstrument, far: FuturesInstrument, direction: CarryDirection | str,
                 contracts: int, near_price, spread, convention: SpreadConvention | str, account_id: str,
                 executed_at: datetime, trade_date: date | None = None,
                 source: str = "") -> tuple[FuturesTrade, FuturesTrade]:
    """The two linked trades of a carry between prompt dates.

    ``spread`` is quoted under the stated ``convention`` (venues differ:
    far minus near, or near minus far); there is no default. The far leg
    is priced so the legs reproduce the agreed carry exactly. Both trades
    carry the carry id, direction, leg and convention in their metadata.
    """
    convention = SpreadConvention(convention)
    direction = CarryDirection(direction)
    if not _is_prompt(near) or not _is_prompt(far):
        raise FuturesValidationError("A carry moves a position between daily prompt dates")
    if near.product_id != far.product_id:
        raise FuturesValidationError("A carry is between prompt dates of one product")
    if far.maturity.start <= near.maturity.start:
        raise FuturesValidationError("The far prompt is after the near prompt")
    if type(contracts) is not int or contracts <= 0:
        raise InvalidFuturesQuantityError("A carry is for a positive whole number of contracts")
    near_price = exact_decimal(near_price, "near_price")
    spread = exact_decimal(spread, "spread")
    far_price = near_price + spread if convention is SpreadConvention.FAR_MINUS_NEAR else near_price - spread
    sides = (TradeSide.BUY, TradeSide.SELL) if direction is CarryDirection.BORROWING else (TradeSide.SELL,
                                                                                          TradeSide.BUY)
    trades = []
    for leg, instrument, side, price in (("near", near, sides[0], near_price), ("far", far, sides[1], far_price)):
        meta = InstrumentMetadata(attributes=MappingProxyType({
            "carry_id": carry_id, "carry_direction": direction.value, "carry_leg": leg,
            "carry_spread": str(spread), "carry_convention": convention.value, "carry_source": source}))
        trades.append(FuturesTrade(trade_id=f"{carry_id}:{leg}", instrument=instrument, account_id=account_id,
                                   side=side, contracts=contracts, price=price, executed_at=executed_at,
                                   trade_date=trade_date, metadata=meta))
    return trades[0], trades[1]


@dataclass(frozen=True, slots=True, kw_only=True)
class PromptSettlement:
    """Gains and losses of one prompt date realised on that date (collateralised products)."""

    instrument_id: str
    settles_on: date
    contracts: int  # signed, open at the prompt
    amount: Decimal  # settlement currency, positive: received
    currency: str
    trades: tuple[str, ...]


# -- base metals ----------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class BaseMetalFuture(SectorContract):
    """Base metals: daily prompt dates, warrants, approved brands and warehouse locations."""

    sector: ClassVar[str] = "base metals"

    approved_brands: frozenset[str] = frozenset()
    brand_source: str = ""
    warehouse_locations: frozenset[str] = frozenset()  # defaults to the contract's locations

    def _check(self) -> None:
        object.__setattr__(self, "approved_brands", names(self.approved_brands, "approved_brands"))
        object.__setattr__(self, "warehouse_locations", names(self.warehouse_locations, "warehouse_locations"))
        if self.contract.variant(ContractVariant.DAILY_PROMPT) is None:
            self._fail("base metals list a contract per prompt date (daily prompt rules)")
        if self.deliverable:
            self._require_deliverable("Warrant delivery")
            if self.contract.delivery_terms.delivery_style is not DeliveryStyle.WARRANT_TRANSFER:
                self._fail("base metals deliver by warrant transfer")
        if self.approved_brands and not self.brand_source.strip():
            self._fail("the approved brand list names its source")
        self._require_known_locations(self.warehouse_locations, "warehouse_locations")

    @property
    def prompt_date(self) -> date:
        return self.contract.maturity.start

    @property
    def variation(self) -> PromptVariation:
        return prompt_variation(self.contract)

    def deliverable_spec(self) -> DeliverableSpec:
        """Eligible warrants: approved brands at the stated warehouses."""
        return deliverable_spec(self.contract, brands=self.approved_brands,
                                locations=self.warehouse_locations or None,
                                source=self.brand_source or "contract terms")

    def prompt_settlement(self, trades: Iterable[FuturesTrade], *, prompt_price) -> PromptSettlement:
        """The amount realised on the prompt date: sum of n x multiplier x (prompt price - trade price).

        Only for collateralised products, whose gains and losses wait for
        the prompt; a settled-to-market product has already paid them as
        daily variation.
        """
        if self.variation is not PromptVariation.AT_PROMPT:
            raise FuturesValidationError(f"{self.instrument_id} pays variation daily; use the settlement chain")
        price = exact_decimal(prompt_price, "prompt_price")
        multiplier = self.contract.economics.multiplier
        amount, net, ids = Decimal(0), 0, []
        for trade in trades:
            if trade.instrument.instrument_id != self.contract.instrument_id:
                raise FuturesValidationError(f"Trade {trade.trade_id} is in another prompt date")
            signed = trade.contracts if trade.side is TradeSide.BUY else -trade.contracts
            amount += signed * multiplier * (price - trade.price)
            net += signed
            ids.append(str(trade.trade_id))
        return PromptSettlement(instrument_id=self.instrument_id, settles_on=self.prompt_date, contracts=net,
                                amount=amount, currency=self.contract.economics.currency, trades=tuple(ids))


# -- precious metals ------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class BarCheck:
    gross_weight: Decimal
    fineness: Decimal
    fine_weight: Decimal
    acceptable: bool
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class PreciousMetalFuture(SectorContract):
    """Precious metals: fine weight, bar weight tolerances and vault warrants.

    ``bar_tolerance`` is a fraction of ``bar_weight`` either side.
    """

    sector: ClassVar[str] = "precious metals"

    minimum_fineness: Decimal
    bar_unit: str
    bar_weight: Decimal | None = None
    bar_tolerance: Decimal | None = None
    vault_locations: frozenset[str] = frozenset()
    source: str = "contract specification"

    def _check(self) -> None:
        self._require_deliverable("Vault delivery")
        if self.contract.delivery_terms.delivery_style is not DeliveryStyle.WARRANT_TRANSFER:
            self._fail("precious metals deliver by vault warrant")
        fineness = exact_decimal(self.minimum_fineness, "minimum_fineness", positive=True, allow_zero=False)
        if fineness > 1:
            self._fail("fineness is a fraction of 1 (e.g. 0.995)")
        object.__setattr__(self, "minimum_fineness", fineness)
        object.__setattr__(self, "bar_unit", text(self.bar_unit, "bar_unit"))
        if (self.bar_weight is None) != (self.bar_tolerance is None):
            self._fail("a bar weight and its tolerance are stated together")
        if self.bar_weight is not None:
            object.__setattr__(self, "bar_weight", exact_decimal(self.bar_weight, "bar_weight", positive=True,
                                                                 allow_zero=False))
            tolerance = exact_decimal(self.bar_tolerance, "bar_tolerance")
            if not 0 <= tolerance < 1:
                self._fail("bar_tolerance is a fraction between 0 and 1")
            object.__setattr__(self, "bar_tolerance", tolerance)
        object.__setattr__(self, "vault_locations", names(self.vault_locations, "vault_locations"))
        self._require_known_locations(self.vault_locations, "vault_locations")

    def fine_weight(self, gross_weight, fineness) -> Decimal:
        return exact_decimal(gross_weight, "gross_weight", positive=True) * exact_decimal(fineness, "fineness")

    def check_bar(self, *, gross_weight, fineness, unit: str) -> BarCheck:
        gross = exact_decimal(gross_weight, "gross_weight", positive=True, allow_zero=False)
        fine = exact_decimal(fineness, "fineness", positive=True, allow_zero=False)
        reasons = []
        if unit != self.bar_unit:
            reasons.append(f"weighed in {unit}, bars are stated in {self.bar_unit}")
        if fine < self.minimum_fineness:
            reasons.append(f"fineness {fine} is below {self.minimum_fineness}")
        if self.bar_weight is not None and unit == self.bar_unit:
            low = self.bar_weight * (1 - self.bar_tolerance)
            high = self.bar_weight * (1 + self.bar_tolerance)
            if not low <= gross <= high:
                reasons.append(f"gross weight {gross} is outside {low} to {high}")
        return BarCheck(gross_weight=gross, fineness=fine, fine_weight=gross * fine, acceptable=not reasons,
                        reasons=tuple(reasons))


# -- content-basis metals -------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class ContentBasis:
    """What the price refers to: an element, on a contained or oxide basis, at a reference content.

    ``reference_content`` is a fraction (0.62 for 62% iron); ``chemical_form``
    names the compound (for example a carbonate or hydroxide) where the
    price is for a chemical rather than the metal.
    """

    element: str
    basis: str  # "contained", "oxide", "dry metric tonne unit", ... as configured
    reference_content: Decimal | None = None
    chemical_form: str | None = None
    source: str = "contract specification"

    def __post_init__(self):
        object.__setattr__(self, "element", text(self.element, "element"))
        object.__setattr__(self, "basis", text(self.basis, "basis"))
        if self.reference_content is not None:
            content = exact_decimal(self.reference_content, "reference_content", positive=True, allow_zero=False)
            if content > 1:
                raise FuturesValidationError("reference_content is a fraction of 1")
            object.__setattr__(self, "reference_content", content)

    def contained(self, quantity, content=None) -> Decimal:
        """Contained element in ``quantity`` at ``content`` (the reference content by default)."""
        share = self.reference_content if content is None else exact_decimal(content, "content", positive=True)
        if share is None:
            raise FuturesValidationError(f"No content stated for {self.element}")
        return exact_decimal(quantity, "quantity", positive=True) * share


def _check_assessed(contract: SectorContract, index: BenchmarkReference, why: str,
                    *sources: FinalPriceSource) -> None:
    contract._require_final_price(why, *sources)
    if not isinstance(index, BenchmarkReference):
        contract._fail("the index or assessment is a BenchmarkReference")
    observable = contract.contract.settlement_terms.final_price.observable_id
    if observable is not None and observable != index.benchmark_id:
        contract._fail(f"the final price observes {observable}, not {index.benchmark_id}")
    if FinalPriceSource.PERIOD_AVERAGE in sources and contract.final_price_source is FinalPriceSource.PERIOD_AVERAGE \
            and contract.contract.variant(ContractVariant.AVERAGE_PRICE) is None:
        contract._fail("index-average settlement needs averaging rules")


@dataclass(frozen=True, slots=True, kw_only=True)
class FerrousFuture(SectorContract):
    """Ferrous metals and ores: index-average settlement, with a content basis for ores."""

    sector: ClassVar[str] = "ferrous metals and ores"

    index: BenchmarkReference
    content: ContentBasis | None = None

    def _check(self) -> None:
        _check_assessed(self, self.index, "A ferrous contract", FinalPriceSource.PERIOD_AVERAGE)
        if self.content is not None and not isinstance(self.content, ContentBasis):
            self._fail("content is a ContentBasis")

    def contained(self, quantity, content=None) -> Decimal:
        if self.content is None:
            raise FuturesValidationError(f"{self.instrument_id} states no content basis")
        return self.content.contained(quantity, content)


@dataclass(frozen=True, slots=True, kw_only=True)
class BatteryMetalFuture(SectorContract):
    """Battery metals: chemical form and contained-metal basis, settled on a price assessment."""

    sector: ClassVar[str] = "battery metals"

    assessment: BenchmarkReference
    content: ContentBasis

    def _check(self) -> None:
        _check_assessed(self, self.assessment, "A battery-metal contract", FinalPriceSource.INDEX_FIXING,
                        FinalPriceSource.PERIOD_AVERAGE)
        if not isinstance(self.content, ContentBasis):
            self._fail("content is a ContentBasis")
        if self.content.chemical_form is None:
            self._fail("a battery-metal contract states the chemical form it prices")

    def contained_metal(self, quantity, content=None) -> Decimal:
        return self.content.contained(quantity, content)

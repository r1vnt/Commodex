"""Validated futures terms: final price, settlement and delivery.

Terms are fixed by the product specification; nothing here is negotiated per
trade, and nothing here carries a price or a side. The settlement terms map
onto the shared Base settlement records, so existing consumers read a future's
settlement definition and daily and final requirements without a special case.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from typing import ClassVar

from ...core.conventions.settlement.enums import SettlementMethod
from ..base.settlement import (
    DailySettlementRequirement,
    FinalSettlementRequirement,
    SettlementOutcome,
)
from ..base.types import SettlementDefinition
from .enums import (
    ContractVariant,
    DeliveryStyle,
    FinalPriceSource,
    FinalSettlementStyle,
    VariationTreatment,
)
from .exceptions import FuturesValidationError
from .quotation.settlement_precision import SettlementPrecision
from .references import (
    CalendarReference,
    ConventionReference,
    GradeReference,
    LocationReference,
)

__all__ = [
    "ContractVariantTerms",
    "FinalPriceTerms",
    "FuturesDeliveryTerms",
    "FuturesSettlementTerms",
    "check_variants",
]

_METHODS = {FinalSettlementStyle.PHYSICAL: SettlementMethod.PHYSICAL, FinalSettlementStyle.CASH: SettlementMethod.CASH,
            FinalSettlementStyle.ELECTIVE: SettlementMethod.OPTIONAL}


def _opt_text(value, name):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise FuturesValidationError(f"{name} cannot be blank")
    return value.strip()


@dataclass(frozen=True, slots=True, kw_only=True)
class FinalPriceTerms:
    """How the final settlement price is determined.

    ``observable_id`` names the price the rules use (the exchange settlement,
    an index or the averaged benchmark). A period average may leave its window
    out at product level, meaning each listed maturity's own period; an
    auction needs the auction reference.
    """

    source: FinalPriceSource
    observable_id: str | None = None
    window_start: date | None = None
    window_end: date | None = None
    auction_reference: str | None = None
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "source", FinalPriceSource(self.source))
        for name in ("observable_id", "auction_reference"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        window = (self.window_start, self.window_end)
        if any(d is not None and type(d) is not date for d in window):
            raise FuturesValidationError("The averaging window is given as dates")
        if self.source is FinalPriceSource.PERIOD_AVERAGE:
            # Both dates or neither: a product leaves the window out, and each listed maturity
            # averages over its own period unless it states another window.
            if (window.count(None) == 1) or (None not in window and self.window_end < self.window_start):
                raise FuturesValidationError("A period-average window has a start and an end, in order")
        elif any(d is not None for d in window):
            raise FuturesValidationError("Only a period-average final price has an averaging window")
        if self.source is FinalPriceSource.AUCTION and self.auction_reference is None:
            raise FuturesValidationError("An auction final price needs the auction reference")
        if self.source in (FinalPriceSource.INDEX_FIXING, FinalPriceSource.PERIOD_AVERAGE) \
                and self.observable_id is None:
            raise FuturesValidationError("Name the index or benchmark the final price is taken from")


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesSettlementTerms:
    """Variation and final settlement as the product rules define them.

    ``final_settlement`` is physical, cash or elective; an elective contract
    names the outcome that applies when no election is made.
    ``settlement_currency`` defaults to the contract currency.
    """

    final_settlement: FinalSettlementStyle
    final_price: FinalPriceTerms
    variation: VariationTreatment = VariationTreatment.SETTLED_TO_MARKET
    settlement_currency: str | None = None
    elective_default: FinalSettlementStyle | None = None
    calendar_reference: CalendarReference | None = None
    convention_reference: ConventionReference | None = None
    settlement_precision: SettlementPrecision | None = None  # the settlement price grid, apart from the tick

    def __post_init__(self):
        object.__setattr__(self, "final_settlement", FinalSettlementStyle(self.final_settlement))
        if self.settlement_precision is not None and not isinstance(self.settlement_precision, SettlementPrecision):
            raise FuturesValidationError("settlement_precision must be a SettlementPrecision")
        object.__setattr__(self, "variation", VariationTreatment(self.variation))
        if not isinstance(self.final_price, FinalPriceTerms):
            raise FuturesValidationError("Supply the final price terms")
        if self.settlement_currency is not None:
            object.__setattr__(self, "settlement_currency", _opt_text(self.settlement_currency,
                                                                      "settlement_currency").upper())
        if self.final_settlement is FinalSettlementStyle.ELECTIVE:
            if self.elective_default is None:
                raise FuturesValidationError("An elective contract names its default outcome")
            default = FinalSettlementStyle(self.elective_default)
            if default is FinalSettlementStyle.ELECTIVE:
                raise FuturesValidationError("The elective default is physical or cash")
            object.__setattr__(self, "elective_default", default)
        elif self.elective_default is not None:
            raise FuturesValidationError("Only an elective contract has an elective default")
        for name, kind in (("calendar_reference", CalendarReference), ("convention_reference", ConventionReference)):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), kind):
                raise FuturesValidationError(f"{name} must be a {kind.__name__}")

    def with_window(self, start: date, end: date) -> FuturesSettlementTerms:
        """These terms with the averaging window set, for a period average that left it open."""
        return replace(self, final_price=replace(self.final_price, window_start=start, window_end=end))

    @property
    def deliverable(self) -> bool:
        """Physical delivery can arise (physical or elective contracts)."""
        return self.final_settlement is not FinalSettlementStyle.CASH

    def settlement_definition(self, currency: str) -> SettlementDefinition:
        return SettlementDefinition(
            settlement_method=_METHODS[self.final_settlement].value,
            settlement_currency=self.settlement_currency or currency,
            delivery_mechanism="exchange_delivery" if self.deliverable else None,
            convention_reference=self.convention_reference,
            parameters={"variation": self.variation.value, "final_price_source": self.final_price.source.value},
        )

    def daily_requirement(self, currency: str) -> DailySettlementRequirement:
        return DailySettlementRequirement(
            required=True, currency=self.settlement_currency or currency,
            calendar_id=self.calendar_reference.calendar_id if self.calendar_reference else None,
            requires_variation_margin=True,
            description=f"daily variation ({self.variation.value})",
        )

    def final_requirement(self, currency: str) -> FinalSettlementRequirement:
        outcomes = {FinalSettlementStyle.CASH: (SettlementOutcome.CASH_PAYMENT,),
                    FinalSettlementStyle.PHYSICAL: (SettlementOutcome.PHYSICAL_DELIVERY,),
                    FinalSettlementStyle.ELECTIVE: (SettlementOutcome.CASH_PAYMENT,
                                                    SettlementOutcome.PHYSICAL_DELIVERY)}[self.final_settlement]
        return FinalSettlementRequirement(
            method=_METHODS[self.final_settlement], supported_outcomes=outcomes,
            currency=self.settlement_currency or currency,
            calendar_id=self.calendar_reference.calendar_id if self.calendar_reference else None,
            requires_prior_variation_reference=True,
            description=f"final settlement from {self.final_price.source.value}",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesDeliveryTerms:
    """Where, what and how a deliverable contract is delivered.

    ``delivery_start``/``delivery_end`` bound the delivery window (a full
    period for power and gas). A product may leave a full-period window out:
    each listed maturity then delivers through its own period. Warrant and registry transfers name the
    warrant system or registry; physical styles name at least one location.
    ``tender_by`` is the side that initiates delivery (usually the seller).
    """

    delivery_style: DeliveryStyle
    locations: tuple[LocationReference, ...] = ()
    grades: tuple[GradeReference, ...] = ()
    delivery_start: date | None = None
    delivery_end: date | None = None
    warrant_system: str | None = None
    registry_id: str | None = None
    tender_by: str = "seller"
    calendar_reference: CalendarReference | None = None
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        object.__setattr__(self, "delivery_style", DeliveryStyle(self.delivery_style))
        object.__setattr__(self, "locations", tuple(self.locations))
        object.__setattr__(self, "grades", tuple(self.grades))
        if not all(isinstance(loc, LocationReference) for loc in self.locations):
            raise FuturesValidationError("Delivery locations are LocationReference records")
        if not all(isinstance(grade, GradeReference) for grade in self.grades):
            raise FuturesValidationError("Deliverable grades are GradeReference records")
        for name in ("warrant_system", "registry_id"):
            object.__setattr__(self, name, _opt_text(getattr(self, name), name))
        window = (self.delivery_start, self.delivery_end)
        if any(d is not None and type(d) is not date for d in window):
            raise FuturesValidationError("The delivery window is given as dates")
        if None not in window and self.delivery_end < self.delivery_start:
            raise FuturesValidationError("Delivery cannot end before it starts")
        style = self.delivery_style
        if window.count(None) == 1:
            raise FuturesValidationError("A delivery window has a start and an end")
        if style is DeliveryStyle.REGISTRY_TRANSFER and self.registry_id is None:
            raise FuturesValidationError("A registry transfer names the registry")
        if style is DeliveryStyle.WARRANT_TRANSFER and self.warrant_system is None:
            raise FuturesValidationError("A warrant transfer names the warrant system")
        if style is not DeliveryStyle.REGISTRY_TRANSFER and not self.locations:
            raise FuturesValidationError("Physical delivery names at least one delivery location")
        if self.tender_by not in ("seller", "buyer", "either"):
            raise FuturesValidationError("tender_by is 'seller', 'buyer' or 'either'")
        object.__setattr__(self, "notes", tuple(self.notes))

    def with_window(self, start: date, end: date) -> FuturesDeliveryTerms:
        return replace(self, delivery_start=start, delivery_end=end)


# ------------------------------------------------------------------------------------------ contract variants


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractVariantTerms:
    """Base of the contract variants in ``futures.contracts``.

    A variant adds rules to the shared terms; it never re-implements them.
    Products and listed contracts carry their variants and call the hooks:

    * :meth:`check_product` and :meth:`check` reject terms the variant cannot
      have (a differential contract that bars negative prices, a micro
      contract whose size disagrees with its declared ratio);
    * :meth:`specialise` turns a product-level rule into the listed
      maturity's own terms (a pinned reference to the same-month parent, the
      delivered quantity of a power month).

    ``excludes`` names variants a contract cannot combine with this one.
    """

    variant: ClassVar[ContractVariant]
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset()

    def check_product(self, product) -> None:
        """Reject product terms this variant cannot have."""

    def check(self, instrument) -> None:
        """Reject listed-contract terms this variant cannot have."""

    def specialise(self, product, maturity, terms: dict) -> dict:
        """The listed maturity's terms (a dict of FuturesInstrument fields) under this variant."""
        return terms


def check_variants(variants) -> tuple[ContractVariantTerms, ...]:
    """``variants`` as a tuple, each kind once and no excluded combination."""
    variants = tuple(variants)
    if not all(isinstance(v, ContractVariantTerms) for v in variants):
        raise FuturesValidationError("Contract variants are ContractVariantTerms records")
    kinds = [v.variant for v in variants]
    if len(set(kinds)) != len(kinds):
        raise FuturesValidationError("Each contract variant appears once")
    for v in variants:
        clash = v.excludes & set(kinds)
        if clash:
            raise FuturesValidationError(
                f"A {v.variant.value} contract cannot also be {', '.join(sorted(k.value for k in clash))}")
    return variants

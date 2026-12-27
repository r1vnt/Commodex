"""Economic classification of a swap, read from its legs and terms, never from its name.

A confirmation titled "basis swap" that pays fixed against floating is
classified fixed-floating. Classification is a pure function of the
instrument, so two swaps with the same economics always classify the same.
"""

from __future__ import annotations

from dataclasses import dataclass

from .enums import (
    ClearingStatus,
    CurrencyTreatment,
    FeatureKind,
    FxConversionKind,
    LegKind,
    LegStructure,
    PaymentClass,
    PaymentMethod,
    PaymentTiming,
    PriceDetermination,
    QuantityKind,
    ReferenceType,
    SettlementStyle,
)
from .exceptions import UnsupportedSwapTypeError

__all__ = ["LegClassification", "SwapClassification", "classify_swap"]

_PRECEDENCE = [PriceDetermination.LAGGED_AVERAGE, PriceDetermination.WEIGHTED_AVERAGE, PriceDetermination.AVERAGE,
               PriceDetermination.SINGLE_FIXING, PriceDetermination.NONE]
_REFERENCE_PRECEDENCE = [ReferenceType.INDEX, ReferenceType.SPREAD, ReferenceType.BASKET,
                         ReferenceType.SINGLE_BENCHMARK, ReferenceType.NONE]
_QUANTITY_PRECEDENCE = [QuantityKind.PRODUCTION_LINKED, QuantityKind.RATE_BASED, QuantityKind.SCHEDULED,
                        QuantityKind.CONSTANT, QuantityKind.NOTIONAL]


@dataclass(frozen=True, slots=True, kw_only=True)
class LegClassification:
    """One leg along the dimensions that can differ between legs."""

    leg_id: str
    kind: LegKind
    reference: ReferenceType
    price_determination: PriceDetermination
    quantity: QuantityKind
    payment_currency: str
    price_currency: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapClassification:
    """The swap along each classification dimension.

    Where legs differ (a constant fixed leg against a scheduled floating leg),
    the swap-level dimension reports the most demanding value, and ``legs``
    gives each leg's own values.
    """

    leg_structure: LegStructure
    reference: ReferenceType
    price_determination: PriceDetermination
    quantity: QuantityKind
    settlement: SettlementStyle
    payment: PaymentClass
    currency: CurrencyTreatment
    clearing: ClearingStatus
    features: tuple[FeatureKind, ...]  # empty: no optional features
    legs: tuple[LegClassification, ...] = ()

    @property
    def has_features(self) -> bool:
        return bool(self.features)


def _leg_structure(rules) -> LegStructure:
    present = {r.kind for r in rules}
    if LegKind.FORMULA in present:
        return LegStructure.FORMULA
    if LegKind.TOTAL_RETURN in present:
        if present <= {LegKind.TOTAL_RETURN, LegKind.FINANCING, LegKind.FIXED}:
            return LegStructure.RETURN_FINANCING
        raise UnsupportedSwapTypeError("A total-return leg is exchanged for a financing or fixed leg")
    # A financing leg counts as fixed at a fixed rate and as floating on a rate benchmark.
    floating = sum(1 for r in rules if r.observed)
    fixed = len(rules) - floating
    if floating and fixed:
        return LegStructure.FIXED_FLOATING
    if floating:
        return LegStructure.FLOATING_FLOATING
    return LegStructure.FIXED_FIXED


def _currency(instrument) -> CurrencyTreatment:
    settlement = instrument.settlement_terms
    paid = {str(leg.payment_currency) for leg in instrument.legs}
    if settlement.settlement_currency is None and len(paid) > 1:
        return CurrencyTreatment.CROSS_CURRENCY
    used = [settlement.fx_for(leg.price_rule.price_currency, leg.payment_currency)
            for leg in instrument.legs if leg.converted]
    if settlement.settlement_currency is not None:
        used += [settlement.fx_for(c, settlement.settlement_currency) for c in paid
                 if c != str(settlement.settlement_currency)]
    used = [u for u in used if u is not None]
    if not used:
        return CurrencyTreatment.SINGLE
    if any(u.kind is FxConversionKind.FLOATING_FIXING for u in used):
        return CurrencyTreatment.CONVERTED
    return CurrencyTreatment.QUANTO


def _payment(instrument) -> PaymentClass:
    settlement = instrument.settlement_terms
    if settlement.payment_timing is PaymentTiming.UPFRONT:
        return PaymentClass.UPFRONT
    if settlement.payment_timing is PaymentTiming.DEFERRED:
        return PaymentClass.DEFERRED
    return PaymentClass.NET if settlement.payment_method is PaymentMethod.NET else PaymentClass.GROSS


def classify_swap(instrument) -> SwapClassification:
    """Classify ``instrument`` (a SwapInstrument) by its legs and terms."""
    legs = instrument.legs
    rules = [leg.price_rule for leg in legs]
    return SwapClassification(
        leg_structure=_leg_structure(rules),
        reference=min((r.reference_type for r in rules), key=_REFERENCE_PRECEDENCE.index),
        price_determination=min((r.determination for r in rules), key=_PRECEDENCE.index),
        quantity=min((leg.quantity_rule.kind for leg in legs), key=_QUANTITY_PRECEDENCE.index),
        settlement=instrument.settlement_terms.settlement_style,
        payment=_payment(instrument),
        currency=_currency(instrument),
        clearing=instrument.conventions.clearing,
        features=tuple(sorted({f.kind for f in instrument.features}, key=list(FeatureKind).index)),
        legs=tuple(LegClassification(
            leg_id=str(leg.leg_id), kind=leg.kind, reference=leg.price_rule.reference_type,
            price_determination=leg.price_rule.determination, quantity=leg.quantity_rule.kind,
            payment_currency=str(leg.payment_currency), price_currency=str(leg.price_rule.price_currency))
            for leg in legs),
    )

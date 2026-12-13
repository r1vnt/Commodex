"""Validate local compatibility only. External references resolve in Core."""

from typing import TYPE_CHECKING

from .enums import SettlementEvent, SettlementMethod
from .hybrid import HybridObligationType, HybridSettlementConvention
from .optional import SettlementElectionPolicy
from .payment_terms import PaymentTermsRule
from .rounding import RoundingSchedule
from .settlement_currency import SettlementCurrencyRule
from .settlement_quantity import SettlementQuantityRule
from .variation_settlement import validate_variation

if TYPE_CHECKING:
    from .types import SettlementSpecification


def validate_settlement_specification(spec: "SettlementSpecification") -> None:
    if spec.variation is not None:
        validate_variation(spec.variation)
    for value, kind in (
        (spec.quantity_rule, SettlementQuantityRule), (spec.currency_rule, SettlementCurrencyRule),
        (spec.rounding, RoundingSchedule), (spec.payment_terms, PaymentTermsRule),
        (spec.election_policy, SettlementElectionPolicy), (spec.hybrid, HybridSettlementConvention),
    ):
        if value is not None and not isinstance(value, kind):
            raise TypeError(f"Expected {kind.__name__}")
    lag = spec.settlement_lag_days
    if lag is not None and (type(lag) is not int or lag < 0):
        raise ValueError("Settlement lag must be a non-negative integer")
    if (spec.method == SettlementMethod.OPTIONAL) != (spec.election_policy is not None):
        raise ValueError("Only optional settlement requires an election policy")
    if (spec.method == SettlementMethod.HYBRID) != (spec.hybrid is not None):
        raise ValueError("Only hybrid settlement requires a hybrid convention")
    if spec.hybrid:
        hybrid = spec.hybrid
        if SettlementEvent.PROVISIONAL_SETTLEMENT in spec.payment_events and not hybrid.allow_provisional:
            raise ValueError("Hybrid convention prohibits provisional payment")
        if hybrid.method != spec.method or hybrid.event != SettlementEvent.FINAL_SETTLEMENT:
            raise ValueError("Expected a final hybrid settlement convention")
        if lag is not None and lag != hybrid.settlement_lag_days:
            raise ValueError("Conflicting hybrid settlement lag")
        if spec.calendar_id and hybrid.calendar_id and spec.calendar_id != hybrid.calendar_id:
            raise ValueError("Conflicting hybrid settlement calendar")
        if spec.delivery_mechanism and all(
            leg.obligation_type == HybridObligationType.CASH for leg in hybrid.legs
        ):
            raise ValueError("Cash-only hybrid cannot specify delivery")
    if spec.currency_rule and spec.currency_rule.quote_currency:
        routes = spec.election_policy.options if spec.election_policy else (spec,)
        for route in routes:
            reference = route.reference or spec.reference
            if reference:
                currency = reference.price_rule.currency
                if currency and currency != spec.currency_rule.quote_currency:
                    raise ValueError("Reference currency conflicts with quoted currency")

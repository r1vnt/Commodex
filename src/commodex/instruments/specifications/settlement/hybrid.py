"""Inspect declared Core legs without producing live obligations."""

from ....core.conventions.settlement import (
    HybridArrangement, HybridObligationType, HybridSettlementConvention, HybridSettlementLeg,
)
from .enums import SettlementOutcome
from .physical import DeliveryMechanism, physical_outcome


def hybrid_outcomes(convention: HybridSettlementConvention,
                    mechanism: DeliveryMechanism | None) -> set[SettlementOutcome]:
    results = set()
    if len(convention.legs) > 1:
        results.add(SettlementOutcome.MULTIPLE_OBLIGATIONS)
    for leg in convention.legs:
        if leg.obligation_type != HybridObligationType.PHYSICAL:
            results.add(SettlementOutcome.CASH_OBLIGATION)
        if leg.obligation_type != HybridObligationType.CASH:
            results.add(physical_outcome(mechanism))
        if leg.provisional:
            results.add(SettlementOutcome.PROVISIONAL_PAYMENT)
    if convention.arrangement == HybridArrangement.OPTIONAL_SETTLEMENT:
        results.add(SettlementOutcome.CONDITIONAL_ELECTION)
    if convention.arrangement == HybridArrangement.PROVISIONAL_PRICING and any(
        not leg.provisional and leg.obligation_type == HybridObligationType.CASH
        for leg in convention.legs
    ):
        results.add(SettlementOutcome.FINAL_PAYMENT_ADJUSTMENT)
    return results

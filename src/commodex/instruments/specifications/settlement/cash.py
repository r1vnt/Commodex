"""Permitted payment stages over the life of a settlement."""

from .enums import SettlementEvent, SettlementOutcome

PAYMENT_OUTCOMES = {
    SettlementEvent.PROVISIONAL_SETTLEMENT: SettlementOutcome.PROVISIONAL_PAYMENT,
    SettlementEvent.TRUE_UP: SettlementOutcome.FINAL_PAYMENT_ADJUSTMENT,
}


def payment_outcomes(events, reference) -> set[SettlementOutcome]:
    if any(event not in PAYMENT_OUTCOMES for event in events):
        raise ValueError("Payment stages must be provisional settlement or true-up")
    results = {PAYMENT_OUTCOMES[event] for event in events}
    if reference and reference.permits_adjustment:
        results.add(SettlementOutcome.FINAL_PAYMENT_ADJUSTMENT)
    return results

"""Mapping from low-level ``PayoffResult`` to typed ``BaseSettlementOutcome`` obligations (Section 32)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..types import PayoffResult
from .cash import CashSettlementOutcome
from .entitlement import EntitlementSettlementOutcome
from .hybrid import HybridSettlementOutcome
from .physical import PhysicalSettlementOutcome
from .position_creation import PositionCreationOutcome
from .service import ServiceSettlementOutcome
from .types import BaseSettlementOutcome, NoFurtherObligationOutcome, PositionDirection

__all__ = ("map_payoff_result_to_settlement_outcome",)


def map_payoff_result_to_settlement_outcome(
    result: PayoffResult,
    *,
    commodity_reference: str = "COMMODITY",
    entitlement_reference: str = "ENTITLEMENT",
    underlying_reference: str = "UNDERLYING",
    facility_reference: str = "FACILITY",
    event_reference: str | None = None,
    timing_reference: str | None = None,
    treat_zero_as_no_obligation: bool = False,
) -> BaseSettlementOutcome:
    """Map a completed :class:`PayoffResult` into its canonical typed settlement outcome."""
    if result.status is not EvaluationStatus.COMPLETE:
        raise ValueError(
            f"Cannot map incomplete PayoffResult {result.payoff_id!r} (status={result.status.value}) to settlement outcome"
        )

    pid = str(result.payoff_id)
    if result.outcome_type is PayoffOutcomeType.COMPOSITE and result.component_results:
        mapped = tuple(
            map_payoff_result_to_settlement_outcome(
                comp,
                commodity_reference=commodity_reference,
                entitlement_reference=entitlement_reference,
                underlying_reference=underlying_reference,
                facility_reference=facility_reference,
                event_reference=event_reference,
                timing_reference=timing_reference,
                treat_zero_as_no_obligation=treat_zero_as_no_obligation,
            )
            for comp in result.component_results
        )
        return HybridSettlementOutcome(
            outcome_id=f"{pid}:hybrid",
            outcomes=mapped,
            event_reference=event_reference,
            timing_reference=timing_reference,
            diagnostics=result.diagnostics,
        )

    if result.outcome_type is PayoffOutcomeType.CASH:
        amt = result.value if result.value is not None else Decimal("0")
        if treat_zero_as_no_obligation and amt == Decimal("0"):
            return NoFurtherObligationOutcome(
                outcome_id=f"{pid}:none",
                event_reference=event_reference,
                timing_reference=timing_reference,
                diagnostics=result.diagnostics,
            )
        if result.currency is None:
            raise ValueError(f"Cash PayoffResult {pid!r} missing required currency")
        return CashSettlementOutcome(
            outcome_id=f"{pid}:cash",
            amount=amt,
            currency=result.currency,
            event_reference=event_reference,
            timing_reference=timing_reference,
            diagnostics=result.diagnostics,
        )

    if result.outcome_type is PayoffOutcomeType.QUANTITY:
        qty = result.quantity if result.quantity is not None else (result.value or Decimal("0"))
        return PhysicalSettlementOutcome(
            outcome_id=f"{pid}:physical",
            commodity_reference=commodity_reference,
            quantity=abs(qty),
            unit=result.unit or "unit",
            event_reference=event_reference,
            timing_reference=timing_reference,
            diagnostics=result.diagnostics,
        )

    if result.outcome_type is PayoffOutcomeType.ENTITLEMENT:
        qty = result.quantity if result.quantity is not None else (result.value or Decimal("0"))
        return EntitlementSettlementOutcome(
            outcome_id=f"{pid}:entitlement",
            entitlement_reference=entitlement_reference,
            quantity=abs(qty),
            unit=result.unit or "certificate",
            event_reference=event_reference,
            timing_reference=timing_reference,
            diagnostics=result.diagnostics,
        )

    if result.outcome_type is PayoffOutcomeType.POSITION_CREATION:
        qty = result.quantity if result.quantity is not None else Decimal("1")
        entry_px = result.value if result.value is not None else Decimal("0")
        return PositionCreationOutcome(
            outcome_id=f"{pid}:position",
            underlying_reference=underlying_reference,
            direction=PositionDirection.LONG if qty >= Decimal("0") else PositionDirection.SHORT,
            quantity=abs(qty),
            contractual_entry_price=entry_px,
            price_currency=result.currency,
            event_reference=event_reference,
            timing_reference=timing_reference,
            diagnostics=result.diagnostics,
        )

    # SERVICE
    qty = result.quantity if result.quantity is not None else (result.value or Decimal("0"))
    return ServiceSettlementOutcome(
        outcome_id=f"{pid}:service",
        service_type="commodity_service",
        facility_reference=facility_reference,
        quantity=abs(qty),
        unit=result.unit or "unit",
        event_reference=event_reference,
        timing_reference=timing_reference,
        diagnostics=result.diagnostics,
    )

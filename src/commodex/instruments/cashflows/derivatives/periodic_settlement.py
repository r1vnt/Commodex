"""Periodic derivative settlement cashflow generation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow

__all__ = (
    "PeriodicSettlementPeriod",
    "build_periodic_settlement_cashflows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodicSettlementPeriod:
    """Single periodic settlement window and its observed inputs."""

    period_id: str
    accrual_start: date | None = None
    accrual_end: date | None = None
    determination_date: date | None = None
    payment_date: date | None = None
    observations: Mapping[str, Any] = field(default_factory=dict)
    payoff_context: PayoffContext | None = None


def build_periodic_settlement_cashflows(
    *,
    cashflow_id_prefix: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    nominal_payer: PartyReference,
    nominal_receiver: PartyReference,
    payoff: PayoffProtocol,
    periods: Sequence[PeriodicSettlementPeriod],
    cashflow_type: CashFlowType = CashFlowType.PERIODIC_SETTLEMENT,
    economic_purpose: EconomicPurpose = EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
    perspective_party: PartyReference | str | None = None,
    leg_id: LegId | str | None = None,
    obligation_id: ObligationId | str | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
    metadata: CashFlowMetadata | None = None,
) -> tuple[CashFlow, ...]:
    """Evaluate ``payoff`` across each periodic settlement period and return immutable ``CashFlow`` records."""
    flows: list[CashFlow] = []
    for period in periods:
        ctx = (
            period.payoff_context
            if period.payoff_context is not None
            else build_payoff_context_from_inputs(observations=period.observations)
        )
        res = payoff.evaluate(ctx)
        flows.append(
            resolve_payoff_result_to_cashflow(
                res,
                cashflow_id=f"{cashflow_id_prefix}-{period.period_id}",
                instrument_id=instrument_id,
                cashflow_type=cashflow_type,
                currency=currency,
                payment_date=period.payment_date,
                nominal_payer=nominal_payer,
                nominal_receiver=nominal_receiver,
                perspective_party=perspective_party,
                determination_date=period.determination_date,
                accrual_start=period.accrual_start,
                accrual_end=period.accrual_end,
                leg_id=leg_id,
                obligation_id=obligation_id,
                economic_purpose=economic_purpose,
                precision_policy=precision_policy,
                provenance=provenance,
                metadata=metadata,
                known_inputs=period.observations,
            )
        )
    return tuple(flows)

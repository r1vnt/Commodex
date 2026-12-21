"""Contractual early-termination, cancellation, break-fee, and closeout cashflows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LifecycleEventId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from .fixed import FixedCashFlowSpec, build_fixed_cashflow

__all__ = (
    "TerminationClauseKind",
    "TerminationCashFlowSpec",
    "build_termination_cashflow",
)


class TerminationClauseKind(StrEnum):
    """Contractual clause producing a termination or closeout transfer."""

    EARLY_TERMINATION = "early_termination"
    CANCELLATION_FEE = "cancellation_fee"
    CLOSEOUT = "closeout"
    BREAK_FEE = "break_fee"


_CLAUSE_TO_CF_TYPE = {
    TerminationClauseKind.EARLY_TERMINATION: CashFlowType.EARLY_TERMINATION,
    TerminationClauseKind.CANCELLATION_FEE: CashFlowType.CANCELLATION_FEE,
    TerminationClauseKind.CLOSEOUT: CashFlowType.CLOSEOUT,
    TerminationClauseKind.BREAK_FEE: CashFlowType.BREAK_FEE,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminationCashFlowSpec:
    """Cashflow arising from an early termination, cancellation, break fee, or closeout clause."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    nominal_payer: PartyReference
    nominal_receiver: PartyReference
    termination_date: date
    payment_date: date | None
    clause_kind: TerminationClauseKind = TerminationClauseKind.EARLY_TERMINATION
    signed_termination_amount: Decimal | None = None
    closeout_payoff: PayoffProtocol | None = None
    termination_reason: str | None = None
    lifecycle_event_id: LifecycleEventId | str | None = None
    economic_purpose: EconomicPurpose | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if type(self.termination_date) is not date:
            raise TypeError("termination_date must be a datetime.date")
        ck = (
            self.clause_kind
            if isinstance(self.clause_kind, TerminationClauseKind)
            else TerminationClauseKind(str(self.clause_kind))
        )
        object.__setattr__(self, "clause_kind", ck)
        if (self.signed_termination_amount is None) == (self.closeout_payoff is None):
            raise ValueError("TerminationCashFlowSpec requires exactly one of signed_termination_amount or closeout_payoff")
        if self.signed_termination_amount is not None:
            object.__setattr__(
                self,
                "signed_termination_amount",
                _exact_decimal(self.signed_termination_amount, "signed_termination_amount"),
            )
        if self.termination_reason is not None:
            object.__setattr__(self, "termination_reason", _text(self.termination_reason, "termination_reason"))


def build_termination_cashflow(
    spec: TerminationCashFlowSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build an immutable termination/closeout :class:`CashFlow` (reversing parties if net closeout is negative)."""
    if not isinstance(spec, TerminationCashFlowSpec):
        raise TypeError(f"Expected TerminationCashFlowSpec, got {type(spec).__name__}")
    cf_type = _CLAUSE_TO_CF_TYPE[spec.clause_kind]
    attrs = dict(spec.metadata.attributes)
    attrs["termination_clause"] = spec.clause_kind.value
    if spec.termination_reason is not None:
        attrs["termination_reason"] = spec.termination_reason
    meta = replace(spec.metadata, attributes=attrs)

    if spec.signed_termination_amount is not None:
        cf = build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                payer=spec.nominal_payer,
                receiver=spec.nominal_receiver,
                payment_date=spec.payment_date,
                determination_date=spec.termination_date,
                fixed_amount=spec.signed_termination_amount,
                cashflow_type=cf_type,
                economic_purpose=spec.economic_purpose,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
            ),
            perspective_party=perspective_party,
        )
        if spec.lifecycle_event_id is not None:
            return replace(cf, lifecycle_event_id=LifecycleEventId(str(spec.lifecycle_event_id)))
        return cf

    assert spec.closeout_payoff is not None
    ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
    res = spec.closeout_payoff.evaluate(ctx)
    cf = resolve_payoff_result_to_cashflow(
        res,
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=cf_type,
        currency=spec.currency,
        payment_date=spec.payment_date,
        nominal_payer=spec.nominal_payer,
        nominal_receiver=spec.nominal_receiver,
        perspective_party=perspective_party,
        determination_date=spec.termination_date,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=spec.economic_purpose,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=meta,
        known_inputs=observations,
    )
    if spec.lifecycle_event_id is not None:
        return replace(cf, lifecycle_event_id=LifecycleEventId(str(spec.lifecycle_event_id)))
    return cf

"""Fixed, floating, and commodity-linked coupon cashflows backed by Core day-count and ``payoffs/``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...payoffs.linear.fixed import FixedPayoff
from ...payoffs.linear.floating import FloatingPayoff
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..schedules.accrual_periods import AccrualPeriodEntry

__all__ = (
    "CouponKind",
    "CouponSpec",
    "build_coupon_cashflows",
)


class CouponKind(StrEnum):
    """Calculation basis for periodic contractual coupon payments."""

    FIXED = "fixed"
    FLOATING = "floating"
    COMMODITY_LINKED = "commodity_linked"


@dataclass(frozen=True, slots=True, kw_only=True)
class CouponSpec:
    """Declarative fixed, floating, or commodity-linked coupon schedule specification."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    notional: Decimal
    kind: CouponKind = CouponKind.FIXED
    fixed_rate: Decimal | None = None
    floating_rate_key: str | None = None
    spread: Decimal = Decimal("0")
    commodity_payoff: PayoffProtocol | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        notional = _exact_decimal(self.notional, "notional")
        if notional < Decimal("0"):
            raise ValueError(f"notional must be >= 0 (got {notional})")
        k = self.kind if isinstance(self.kind, CouponKind) else CouponKind(str(self.kind))
        object.__setattr__(self, "notional", notional)
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "spread", _exact_decimal(self.spread, "spread"))

        if k is CouponKind.FIXED:
            if self.fixed_rate is None:
                raise ValueError("CouponKind.FIXED requires fixed_rate")
            object.__setattr__(self, "fixed_rate", _exact_decimal(self.fixed_rate, "fixed_rate"))
        elif k is CouponKind.FLOATING:
            if self.floating_rate_key is None:
                raise ValueError("CouponKind.FLOATING requires floating_rate_key")
            object.__setattr__(self, "floating_rate_key", _text(self.floating_rate_key, "floating_rate_key"))
        elif k is CouponKind.COMMODITY_LINKED:
            if self.commodity_payoff is None:
                raise ValueError("CouponKind.COMMODITY_LINKED requires commodity_payoff implementing PayoffProtocol")


def build_coupon_cashflows(
    spec: CouponSpec,
    periods: Sequence[AccrualPeriodEntry],
    *,
    period_observations: Sequence[Mapping[str, Any]] | None = None,
    payoff_contexts: Sequence[PayoffContext] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate coupon :class:`CashFlow` records across ``periods`` via ``payoffs/``."""
    if not isinstance(spec, CouponSpec):
        raise TypeError(f"Expected CouponSpec, got {type(spec).__name__}")
    ccy = str(CurrencyCode(str(spec.currency)))
    flows: list[CashFlow] = []

    for idx, period in enumerate(periods):
        cf_id = f"{spec.cashflow_id_prefix}-{period.period_index + 1}"
        obs = period_observations[idx] if period_observations is not None and idx < len(period_observations) else {}
        ctx = (
            payoff_contexts[idx]
            if payoff_contexts is not None and idx < len(payoff_contexts)
            else build_payoff_context_from_inputs(observations=obs)
        )

        if spec.kind is CouponKind.FIXED:
            assert spec.fixed_rate is not None
            payoff = FixedPayoff(
                payoff_id=f"payoff:coupon:fixed:{cf_id}",
                amount=spec.notional * spec.fixed_rate,
                contract_multiplier=period.year_fraction,
                currency=ccy,
            )
            result = payoff.evaluate(ctx)
            formula = "C = Notional * r_fixed * alpha"
            ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="fixed_coupon", currency=ccy)
        elif spec.kind is CouponKind.FLOATING:
            assert spec.floating_rate_key is not None
            payoff = FloatingPayoff(
                payoff_id=f"payoff:coupon:floating:{cf_id}",
                reference_price_key=spec.floating_rate_key,
                quantity=spec.notional,
                contract_multiplier=period.year_fraction,
                spread=spec.spread,
                currency=ccy,
            )
            result = payoff.evaluate(ctx)
            formula = "C = Notional * (r_float + spread) * alpha"
            ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="floating_coupon", currency=ccy)
        else:
            assert spec.commodity_payoff is not None
            result = spec.commodity_payoff.evaluate(ctx)
            formula = f"commodity_linked_coupon:{spec.commodity_payoff.payoff_id}"
            ref = PayoffReference(
                payoff_id=str(spec.commodity_payoff.payoff_id),
                payoff_type="commodity_linked_coupon",
                is_linear=False,
                currency=ccy,
            )

        known = {"notional": spec.notional, "year_fraction": period.year_fraction, **dict(obs)}
        flows.append(
            resolve_payoff_result_to_cashflow(
                result,
                cashflow_id=cf_id,
                instrument_id=spec.instrument_id,
                cashflow_type=CashFlowType.COUPON,
                currency=ccy,
                payment_date=period.payment_date,
                nominal_payer=spec.payer,
                nominal_receiver=spec.receiver,
                perspective_party=perspective_party,
                payoff_reference=ref,
                formula=formula,
                accrual_start=period.accrual_start,
                accrual_end=period.accrual_end,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=spec.metadata,
                known_inputs=known,
            )
        )
    return tuple(flows)

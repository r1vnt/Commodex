"""Commodity forward cashflows: cash-settled, deliverable, NDF, average-price, multi-period, partial, and provisional."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...payoffs.enums import EvaluationStatus
from ...payoffs.linear.forward import ForwardPayoff
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, UnresolvedAmount, ZeroAmount
from ..base import CashFlow
from ..contractual.deferred_pricing import DeferredPricingSpec, DeferredPricingStage, build_deferred_pricing_cashflows
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..direction import resolve_signed_obligation
from ..enums import CalculationStatus, CashFlowStatus, CashFlowType, EconomicPurpose, ObligationStatus
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import CurrencyConversion, FXFixing, FXRateSet, Money, _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState

__all__ = (
    "ForwardSettlementMode",
    "ForwardPeriodSpec",
    "ForwardCashFlowSpec",
    "build_forward_cashflows",
)


class ForwardSettlementMode(StrEnum):
    """Settlement structure for a commodity forward contract."""

    CASH_SETTLED = "cash_settled"
    PHYSICAL_DELIVERY = "physical_delivery"
    NON_DELIVERABLE = "non_deliverable"
    AVERAGE_PRICE = "average_price"
    PROVISIONAL_PRICING = "provisional_pricing"


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPeriodSpec:
    """Single settlement or delivery period within a single- or multi-period forward contract."""

    period_id: str
    quantity: Decimal
    delivered_quantity: Decimal | None = None
    contract_price: Decimal
    determination_date: date | None = None
    payment_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    reference_price_key: str = "SETTLEMENT_PRICE"
    settlement_currency: CurrencyCode | str | None = None
    fx_conversion: CurrencyConversion | None = None
    fx_fixing: FXFixing | None = None
    fx_rate_set: FXRateSet | None = None
    physical_obligation_id: ObligationId | str | None = None
    payoff: PayoffProtocol | None = None
    observations: Mapping[str, Any] = field(default_factory=dict)
    payoff_context: PayoffContext | None = None
    provisional_stage: DeferredPricingStage | None = None
    provisional_price_assumption: Decimal | None = None
    provisional_percentage: Decimal = Decimal("1")
    prior_provisional_paid: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.delivered_quantity is not None:
            dq = _exact_decimal(self.delivered_quantity, "delivered_quantity")
            if dq < Decimal("0"):
                raise ValueError(f"delivered_quantity must be >= 0 (got {dq})")
            object.__setattr__(self, "delivered_quantity", dq)
        object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.settlement_currency is not None:
            object.__setattr__(self, "settlement_currency", CurrencyCode(str(self.settlement_currency)))


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardCashFlowSpec:
    """Instrument-independent forward settlement specification supporting cash, physical, NDF, and multi-period flows."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    pricing_currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    settlement_mode: ForwardSettlementMode = ForwardSettlementMode.CASH_SETTLED
    periods: Sequence[ForwardPeriodSpec]
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pricing_currency", CurrencyCode(str(self.pricing_currency)))
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, ForwardSettlementMode)
            else ForwardSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("ForwardCashFlowSpec requires at least one ForwardPeriodSpec")
        object.__setattr__(self, "periods", ps)


def build_forward_cashflows(
    spec: ForwardCashFlowSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate immutable monetary :class:`CashFlow` records for all forward periods.

    For ``PHYSICAL_DELIVERY``, emits only the monetary consideration for the delivered quantity;
    the physical commodity transfer remains a separate non-cash obligation.
    """
    if not isinstance(spec, ForwardCashFlowSpec):
        raise TypeError(f"Expected ForwardCashFlowSpec, got {type(spec).__name__}")

    persp = perspective_party if perspective_party is not None else spec.buyer
    pricing_ccy = CurrencyCode(str(spec.pricing_currency))
    flows: list[CashFlow] = []

    for period in spec.periods:
        cf_id = f"{spec.cashflow_id_prefix}-{period.period_id}"
        eff_qty = period.delivered_quantity if period.delivered_quantity is not None else period.quantity
        settle_ccy = CurrencyCode(str(period.settlement_currency)) if period.settlement_currency else pricing_ccy

        # 1. Provisional pricing forward
        if spec.settlement_mode is ForwardSettlementMode.PROVISIONAL_PRICING:
            payoff = period.payoff or ForwardPayoff(
                payoff_id=f"payoff:fwd:{cf_id}",
                reference_price_key=period.reference_price_key,
                strike_price=Decimal("0"),
                quantity=eff_qty,
                currency=str(pricing_ccy),
            )
            dp_spec = DeferredPricingSpec(
                cashflow_id_prefix=cf_id,
                instrument_id=spec.instrument_id,
                currency=pricing_ccy,
                buyer=spec.buyer,
                seller=spec.seller,
                pricing_payoff=payoff,
                provisional_payment_date=period.payment_date,
                final_payment_date=period.payment_date,
                provisional_price_assumption=period.provisional_price_assumption or period.contract_price,
                quantity=eff_qty,
                provisional_percentage=period.provisional_percentage,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=spec.metadata,
            )
            flows.extend(
                build_deferred_pricing_cashflows(
                    dp_spec,
                    stage=period.provisional_stage or DeferredPricingStage.PROVISIONAL,
                    payoff_context=period.payoff_context,
                    observations=period.observations,
                    prior_provisional_paid=period.prior_provisional_paid,
                    perspective_party=persp,
                )
            )
            continue

        # 2. Deliverable forward -> monetary delivery consideration only; physical delivery stays separate
        if spec.settlement_mode is ForwardSettlementMode.PHYSICAL_DELIVERY:
            attrs = dict(spec.metadata.attributes)
            attrs["contracted_quantity"] = str(period.quantity)
            attrs["delivered_quantity"] = str(eff_qty)
            attrs["is_partial_delivery"] = eff_qty < period.quantity
            if period.physical_obligation_id is not None:
                attrs["physical_obligation_id"] = str(period.physical_obligation_id)
            meta = replace(spec.metadata, attributes=attrs)

            gross_pricing = period.contract_price * eff_qty
            if settle_ccy != pricing_ccy:
                converted = Money(gross_pricing, str(pricing_ccy)).convert(
                    str(settle_ccy),
                    conversion=period.fx_conversion,
                    fx_fixing=period.fx_fixing,
                    fx_rate_set=period.fx_rate_set,
                )
                fixed_spec = FixedCashFlowSpec(
                    cashflow_id=cf_id,
                    instrument_id=spec.instrument_id,
                    currency=settle_ccy,
                    payer=spec.buyer,
                    receiver=spec.seller,
                    payment_date=period.payment_date,
                    determination_date=period.determination_date,
                    accrual_start=period.accrual_start,
                    accrual_end=period.accrual_end,
                    fixed_amount=converted.amount,
                    cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                    economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                    leg_id=spec.leg_id,
                    obligation_id=period.physical_obligation_id or spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=meta,
                )
            else:
                fixed_spec = FixedCashFlowSpec(
                    cashflow_id=cf_id,
                    instrument_id=spec.instrument_id,
                    currency=pricing_ccy,
                    payer=spec.buyer,
                    receiver=spec.seller,
                    payment_date=period.payment_date,
                    determination_date=period.determination_date,
                    accrual_start=period.accrual_start,
                    accrual_end=period.accrual_end,
                    fixed_price=period.contract_price,
                    quantity=eff_qty,
                    cashflow_type=CashFlowType.DELIVERY_PAYMENT,
                    economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                    leg_id=spec.leg_id,
                    obligation_id=period.physical_obligation_id or spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=meta,
                )
            flows.append(build_fixed_cashflow(fixed_spec, perspective_party=persp))
            continue

        # 3. Cash-settled, Non-Deliverable (NDF), and Average-Price forwards via payoffs/
        payoff = period.payoff or ForwardPayoff(
            payoff_id=f"payoff:fwd:{cf_id}",
            reference_price_key=period.reference_price_key,
            strike_price=period.contract_price,
            quantity=eff_qty,
            currency=str(pricing_ccy),
        )
        ctx = (
            period.payoff_context
            if period.payoff_context is not None
            else build_payoff_context_from_inputs(observations=period.observations)
        )
        res = payoff.evaluate(ctx)

        if settle_ccy == pricing_ccy:
            flows.append(
                resolve_payoff_result_to_cashflow(
                    res,
                    cashflow_id=cf_id,
                    instrument_id=spec.instrument_id,
                    cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
                    currency=pricing_ccy,
                    payment_date=period.payment_date,
                    nominal_payer=spec.seller,
                    nominal_receiver=spec.buyer,
                    perspective_party=persp,
                    determination_date=period.determination_date,
                    accrual_start=period.accrual_start,
                    accrual_end=period.accrual_end,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=spec.metadata,
                    known_inputs=period.observations,
                )
            )
            continue

        # Cross-currency / Non-Deliverable settlement: convert resolved payoff explicitly into settle_ccy
        if res.status is not EvaluationStatus.COMPLETE or res.value is None:
            flows.append(
                CashFlow(
                    cashflow_id=CashFlowId(cf_id),
                    instrument_id=InstrumentId(str(spec.instrument_id)),
                    cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
                    amount=UnresolvedAmount(
                        currency=settle_ccy,
                        unresolved_reason="unresolved_ndf_payoff",
                        outstanding_inputs=res.unresolved_requirements or (period.reference_price_key,),
                        payoff_reference=PayoffReference(
                            payoff_id=str(payoff.payoff_id), payoff_type="ndf_forward", currency=str(settle_ccy)
                        ),
                    ),
                    currency=settle_ccy,
                    direction=resolve_signed_obligation(
                        Decimal("1"), str(settle_ccy), nominal_payer=spec.seller, nominal_receiver=spec.buyer
                    ).direction_for(persp),
                    payment_date=period.payment_date,
                    determination_date=period.determination_date,
                    payer=spec.seller,
                    receiver=spec.buyer,
                    economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                    status=CashFlowStatus.UNRESOLVED,
                    state=CashFlowState(calculation_status=CalculationStatus.UNRESOLVED),
                    metadata=spec.metadata,
                )
            )
            continue

        converted = Money(res.value, str(pricing_ccy)).convert(
            str(settle_ccy),
            conversion=period.fx_conversion,
            fx_fixing=period.fx_fixing,
            fx_rate_set=period.fx_rate_set,
        )
        signed_settle = converted.amount
        if spec.precision_policy is not None:
            sign = Decimal("-1") if signed_settle < Decimal("0") else Decimal("1")
            signed_settle = sign * spec.precision_policy.apply(abs(signed_settle))
        obl = resolve_signed_obligation(
            signed_settle, str(settle_ccy), nominal_payer=spec.seller, nominal_receiver=spec.buyer
        )
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="ndf_forward", currency=str(settle_ccy))
        amt: KnownAmount | ZeroAmount = (
            ZeroAmount(currency=settle_ccy, reason="ndf_settled_zero", payoff_reference=ref)
            if obl.magnitude == Decimal("0")
            else KnownAmount(
                value=obl.magnitude,
                currency=settle_ccy,
                payoff_reference=ref,
                known_inputs={"pricing_currency_value": res.value, "pricing_currency": str(pricing_ccy)},
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
        )
        flows.append(
            CashFlow(
                cashflow_id=CashFlowId(cf_id),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=CashFlowType.FORWARD_SETTLEMENT,
                amount=amt,
                currency=settle_ccy,
                direction=obl.direction_for(persp),
                payment_date=period.payment_date,
                determination_date=period.determination_date,
                accrual_start=period.accrual_start,
                accrual_end=period.accrual_end,
                payer=obl.payer,
                receiver=obl.receiver,
                leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                payoff_reference=ref,
                economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                status=CashFlowStatus.CONFIRMED,
                state=CashFlowState(
                    calculation_status=CalculationStatus.DETERMINED,
                    obligation_status=ObligationStatus.EXTINGUISHED
                    if obl.magnitude == Decimal("0")
                    else ObligationStatus.ACTIVE,
                ),
                metadata=spec.metadata,
            )
        )

    return tuple(flows)

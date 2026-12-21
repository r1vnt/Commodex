"""Commodity swap monetary settlement infrastructure generating per-leg obligations prior to netting."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...payoffs.linear.fixed import FixedPayoff
from ...payoffs.linear.floating import FloatingPayoff
from ...payoffs.linear.indexed import IndexComponentSpec, IndexedLinearPayoff
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowComponentKind,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow
from ..status import CashFlowState

__all__ = (
    "SwapCategory",
    "SwapLegSpec",
    "SwapPeriodSpec",
    "SwapCashFlowSpec",
    "SwapSettlementResult",
    "generate_swap_cashflows",
    "build_fixed_floating_swap_cashflow",
)


class SwapCategory(StrEnum):
    """Supported commodity swap structures."""

    FIXED_FOR_FLOATING = "fixed_for_floating"
    FLOATING_FOR_FLOATING = "floating_for_floating"
    BASIS = "basis"
    LOCATION = "location"
    GRADE_QUALITY = "grade_quality"
    CALENDAR_SPREAD = "calendar_spread"
    CRACK_SPREAD = "crack_spread"
    CRUSH_SPREAD = "crush_spread"
    SPARK_SPREAD = "spark_spread"
    DARK_SPREAD = "dark_spread"
    FREIGHT = "freight"
    COMMODITY_RETURN = "commodity_return"
    CROSS_CURRENCY = "cross_currency"
    VOLUME_DEPENDENT = "volume_dependent"
    MULTI_LEG = "multi_leg"


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLegSpec:
    """Single contractual swap leg generating its own gross monetary obligations before netting."""

    leg_id: LegId | str
    payer: PartyReference
    receiver: PartyReference
    currency: CurrencyCode | str
    payoff: PayoffProtocol | None = None
    fixed_price: Decimal | None = None
    floating_reference_key: str | None = None
    multiplier: Decimal = Decimal("1")
    differential: Decimal = Decimal("0")
    quantity: Decimal | None = None
    quantity_key: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        lid = self.leg_id if isinstance(self.leg_id, LegId) else LegId(str(self.leg_id))
        object.__setattr__(self, "leg_id", lid)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        modes = sum(x is not None for x in (self.payoff, self.fixed_price, self.floating_reference_key))
        if modes != 1:
            raise ValueError(
                "SwapLegSpec requires exactly one of payoff, fixed_price, or floating_reference_key"
            )
        if self.fixed_price is not None:
            object.__setattr__(self, "fixed_price", _exact_decimal(self.fixed_price, "fixed_price"))
        if self.floating_reference_key is not None:
            object.__setattr__(
                self, "floating_reference_key", _text(self.floating_reference_key, "floating_reference_key")
            )
        object.__setattr__(self, "multiplier", _exact_decimal(self.multiplier, "multiplier"))
        object.__setattr__(self, "differential", _exact_decimal(self.differential, "differential"))
        if self.quantity is not None:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.payoff is None and self.quantity is None and self.quantity_key is None:
            raise ValueError("Linear SwapLegSpec requires either quantity or quantity_key")
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPeriodSpec:
    """Single settlement period for a swap contract."""

    period_id: str
    accrual_start: date | None = None
    accrual_end: date | None = None
    determination_date: date | None = None
    payment_date: date | None = None
    observations: Mapping[str, Any] = field(default_factory=dict)
    payoff_context: PayoffContext | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapCashFlowSpec:
    """Multi-leg, multi-period commodity swap cashflow specification."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    category: SwapCategory
    legs: Sequence[SwapLegSpec]
    periods: Sequence[SwapPeriodSpec]
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        cat = self.category if isinstance(self.category, SwapCategory) else SwapCategory(str(self.category))
        object.__setattr__(self, "category", cat)
        legs_t = tuple(self.legs)
        if not legs_t:
            raise ValueError("SwapCashFlowSpec requires at least one SwapLegSpec")
        seen_legs: set[str] = set()
        for leg in legs_t:
            if not isinstance(leg, SwapLegSpec):
                raise TypeError("legs must contain SwapLegSpec instances")
            if str(leg.leg_id) in seen_legs:
                raise ValueError(f"Duplicate leg_id {leg.leg_id!r}")
            seen_legs.add(str(leg.leg_id))
        object.__setattr__(self, "legs", legs_t)
        periods_t = tuple(self.periods)
        if not periods_t:
            raise ValueError("SwapCashFlowSpec requires at least one SwapPeriodSpec")
        object.__setattr__(self, "periods", periods_t)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapSettlementResult:
    """Swap settlement output retaining per-leg gross obligations alongside optional netted settlements."""

    category: SwapCategory
    leg_cashflows: tuple[CashFlow, ...]
    net_cashflows: tuple[CashFlow, ...]


def _evaluate_leg_period(
    spec: SwapCashFlowSpec,
    leg: SwapLegSpec,
    period: SwapPeriodSpec,
    *,
    perspective_party: PartyReference | str | None,
) -> CashFlow:
    cf_id = f"{spec.cashflow_id_prefix}-{period.period_id}-{leg.leg_id}"
    ccy = CurrencyCode(str(leg.currency))
    ctx = (
        period.payoff_context
        if period.payoff_context is not None
        else build_payoff_context_from_inputs(observations=period.observations)
    )

    if leg.payoff is not None:
        payoff = leg.payoff
        formula = f"swap_leg:{payoff.payoff_id}"
        res = payoff.evaluate(ctx)
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type=spec.category.value, currency=str(ccy))
    elif leg.fixed_price is not None:
        if leg.quantity is not None:
            payoff = FixedPayoff(
                payoff_id=f"payoff:swap:fixed:{cf_id}",
                amount=leg.fixed_price,
                contract_multiplier=leg.quantity,
                currency=str(ccy),
            )
            res = payoff.evaluate(ctx)
        else:
            assert leg.quantity_key is not None
            payoff = FloatingPayoff(
                payoff_id=f"payoff:swap:fixed_vol:{cf_id}",
                reference_price_key=leg.quantity_key,
                quantity=Decimal("1"),
                participation_factor=leg.fixed_price,
                currency=str(ccy),
            )
            res = payoff.evaluate(ctx)
        formula = "C_leg = Q * K"
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="swap_fixed_leg", currency=str(ccy))
    else:
        assert leg.floating_reference_key is not None
        if leg.multiplier != Decimal("1") or leg.differential != Decimal("0"):
            payoff = IndexedLinearPayoff(
                payoff_id=f"payoff:swap:indexed:{cf_id}",
                components=(IndexComponentSpec(index_key=leg.floating_reference_key, weight=leg.multiplier),),
                quantity=leg.quantity,
                quantity_reference=leg.quantity_key,
                spread=leg.differential,
                strike_price=Decimal("0"),
                currency=str(ccy),
            )
            formula = "C_leg = Q * (a * S_bar + b)"
        else:
            payoff = FloatingPayoff(
                payoff_id=f"payoff:swap:float:{cf_id}",
                reference_price_key=leg.floating_reference_key,
                quantity=leg.quantity,
                quantity_reference=leg.quantity_key,
                currency=str(ccy),
            )
            formula = "C_leg = Q * S_bar"
        res = payoff.evaluate(ctx)
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="swap_floating_leg", currency=str(ccy))

    attrs = dict(spec.metadata.attributes)
    attrs["swap_category"] = spec.category.value
    attrs["period_id"] = period.period_id
    meta = replace(spec.metadata, attributes=attrs)

    return resolve_payoff_result_to_cashflow(
        res,
        cashflow_id=cf_id,
        instrument_id=spec.instrument_id,
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        currency=ccy,
        payment_date=period.payment_date,
        nominal_payer=leg.payer,
        nominal_receiver=leg.receiver,
        perspective_party=perspective_party,
        payoff_reference=ref,
        formula=formula,
        determination_date=period.determination_date,
        accrual_start=period.accrual_start,
        accrual_end=period.accrual_end,
        leg_id=leg.leg_id,
        obligation_id=spec.obligation_id,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        metadata=meta,
        known_inputs=period.observations,
    )


def _net_matching_period_legs(
    spec: SwapCashFlowSpec,
    period: SwapPeriodSpec,
    period_flows: Sequence[CashFlow],
    *,
    perspective_party: PartyReference | str | None,
) -> tuple[CashFlow, ...]:
    """Net resolved leg cashflows sharing currency, payment_date, and bilateral party pair.

    Cross-currency legs and unresolved legs are preserved separately without silent aggregation.
    """
    buckets: dict[tuple[str, date | None, tuple[str, str]], list[CashFlow]] = {}
    unnettable: list[CashFlow] = []

    for cf in period_flows:
        if not cf.is_resolved or cf.payer is None or cf.receiver is None:
            unnettable.append(cf)
            continue
        pair_key = tuple(sorted((cf.payer.party_id, cf.receiver.party_id)))
        key = (str(cf.currency), cf.payment_date, (pair_key[0], pair_key[1]))
        buckets.setdefault(key, []).append(cf)

    result: list[CashFlow] = []
    for (ccy_str, p_date, (party_a_id, party_b_id)), group in sorted(buckets.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2])):
        if len(group) == 1:
            result.append(group[0])
            continue
        # Resolve PartyReference objects for party_a and party_b
        ref_map: dict[str, PartyReference] = {}
        for cf in group:
            assert cf.payer is not None and cf.receiver is not None
            ref_map[cf.payer.party_id] = cf.payer
            ref_map[cf.receiver.party_id] = cf.receiver
        party_a = ref_map[party_a_id]
        party_b = ref_map[party_b_id]

        # Net signed amount from party_a's perspective (positive => party_b pays party_a)
        net_for_a = sum((cf.signed_amount_for_party(party_a) or Decimal("0") for cf in group), Decimal("0"))
        obl = resolve_signed_obligation(net_for_a, ccy_str, nominal_payer=party_b, nominal_receiver=party_a)
        persp = perspective_party if perspective_party is not None else party_a
        persp_ref = persp if isinstance(persp, PartyReference) else ref_map.get(str(persp), party_a)

        ccy = CurrencyCode(ccy_str)
        comps = tuple(
            CashFlowComponent(
                component_id=str(cf.leg_id or cf.cashflow_id),
                kind=CashFlowComponentKind.BASE_AMOUNT,
                amount=cf.amount.value or Decimal("0"),
                currency=ccy,
                direction=cf.direction_for_party(persp_ref),
                description=f"Swap leg {cf.leg_id}",
                reference_id=str(cf.cashflow_id),
            )
            for cf in group
        )
        if obl.magnitude == Decimal("0"):
            amt: KnownAmount | ZeroAmount = ZeroAmount(
                currency=ccy,
                reason="swap_legs_netted_to_zero",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            )
        else:
            amt = KnownAmount(
                value=obl.magnitude,
                currency=ccy,
                formula="net_swap = sum(matching_leg_obligations)",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

        attrs = dict(spec.metadata.attributes)
        attrs["swap_category"] = spec.category.value
        attrs["period_id"] = period.period_id
        attrs["netted_leg_cashflow_ids"] = tuple(str(cf.cashflow_id) for cf in group)
        result.append(
            CashFlow(
                cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{period.period_id}-NET-{ccy}"),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                amount=amt,
                currency=ccy,
                direction=obl.direction_for(persp_ref),
                payment_date=p_date,
                determination_date=period.determination_date,
                accrual_start=period.accrual_start,
                accrual_end=period.accrual_end,
                payer=obl.payer,
                receiver=obl.receiver,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
                status=CashFlowStatus.CONFIRMED,
                state=state,
                components=comps,
                metadata=replace(spec.metadata, attributes=attrs),
            )
        )

    return tuple(result) + tuple(unnettable)


def generate_swap_cashflows(
    spec: SwapCashFlowSpec,
    *,
    net_matching_legs: bool = True,
    perspective_party: PartyReference | str | None = None,
) -> SwapSettlementResult:
    """Generate gross per-leg obligations first, then optionally net matching same-currency period legs."""
    if not isinstance(spec, SwapCashFlowSpec):
        raise TypeError(f"Expected SwapCashFlowSpec, got {type(spec).__name__}")

    all_leg_flows: list[CashFlow] = []
    all_net_flows: list[CashFlow] = []

    for period in spec.periods:
        period_leg_flows = [
            _evaluate_leg_period(spec, leg, period, perspective_party=perspective_party)
            for leg in spec.legs
        ]
        all_leg_flows.extend(period_leg_flows)
        if net_matching_legs:
            all_net_flows.extend(
                _net_matching_period_legs(spec, period, period_leg_flows, perspective_party=perspective_party)
            )
        else:
            all_net_flows.extend(period_leg_flows)

    return SwapSettlementResult(
        category=spec.category,
        leg_cashflows=tuple(all_leg_flows),
        net_cashflows=tuple(all_net_flows),
    )


def build_fixed_floating_swap_cashflow(
    *,
    cashflow_id_prefix: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    fixed_payer: PartyReference,
    floating_payer: PartyReference,
    fixed_price: Decimal,
    floating_reference_key: str,
    quantity: Decimal,
    period_id: str,
    payment_date: date | None,
    determination_date: date | None = None,
    accrual_start: date | None = None,
    accrual_end: date | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> SwapSettlementResult:
    """Convenience builder for ``C_i = Q_i * (S_bar_i - K_i)`` (receive-floating, pay-fixed)."""
    spec = SwapCashFlowSpec(
        cashflow_id_prefix=cashflow_id_prefix,
        instrument_id=instrument_id,
        category=SwapCategory.FIXED_FOR_FLOATING,
        legs=(
            SwapLegSpec(
                leg_id="FIXED",
                payer=fixed_payer,
                receiver=floating_payer,
                currency=currency,
                fixed_price=fixed_price,
                quantity=quantity,
            ),
            SwapLegSpec(
                leg_id="FLOATING",
                payer=floating_payer,
                receiver=fixed_payer,
                currency=currency,
                floating_reference_key=floating_reference_key,
                quantity=quantity,
            ),
        ),
        periods=(
            SwapPeriodSpec(
                period_id=period_id,
                accrual_start=accrual_start,
                accrual_end=accrual_end,
                determination_date=determination_date,
                payment_date=payment_date,
                observations=observations or {},
            ),
        ),
    )
    return generate_swap_cashflows(
        spec,
        net_matching_legs=True,
        perspective_party=perspective_party if perspective_party is not None else fixed_payer,
    )

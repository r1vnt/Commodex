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
from ..resolution import (
    build_payoff_context_from_inputs,
    resolve_payoff_result_to_cashflow,
)
from ..status import CashFlowState

__all__ = (
    "SwapCashFlowSpec",
    "SwapCategory",
    "SwapCorrection",
    "SwapLegSpec",
    "SwapNettingGroup",
    "SwapPeriodSpec",
    "SwapSettlementResult",
    "build_fixed_floating_swap_cashflow",
    "correct_swap_period",
    "generate_swap_cashflows",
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
    """Single contractual swap leg generating its own gross monetary obligations before netting.

    ``periods`` gives the leg its own calculation periods, so a monthly floating leg can face a
    quarterly fixed leg. Without them the leg uses the swap's shared ``SwapCashFlowSpec.periods``.
    ``quantity`` and ``quantity_key`` are defaults: a period's ``leg_quantities`` entry or
    ``quantity`` takes precedence, so step-up and seasonal volumes need no workaround.
    """

    leg_id: LegId | str
    payer: PartyReference
    receiver: PartyReference
    currency: CurrencyCode | str
    payoff: PayoffProtocol | None = None
    fixed_price: Decimal | None = None
    floating_reference_key: str | None = None
    multiplier: Decimal = Decimal(1)
    differential: Decimal = Decimal(0)
    quantity: Decimal | None = None
    quantity_key: str | None = None
    periods: Sequence[SwapPeriodSpec] | None = None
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
            object.__setattr__(self, "quantity", _quantity(self.quantity, "quantity"))
        if self.quantity_key is not None:
            object.__setattr__(self, "quantity_key", _text(self.quantity_key, "quantity_key"))
        if self.periods is not None:
            object.__setattr__(self, "periods", _unique_periods(self.periods, f"leg {lid}"))
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPeriodSpec:
    """One calculation period, with its own payment date and, optionally, its own quantity.

    ``quantity`` applies to every leg calculated over this period; ``leg_quantities`` sets it for
    named legs of a shared period. Either overrides the leg's default quantity.
    """

    period_id: str
    accrual_start: date | None = None
    accrual_end: date | None = None
    determination_date: date | None = None
    payment_date: date | None = None
    observations: Mapping[str, Any] = field(default_factory=dict)
    payoff_context: PayoffContext | None = None
    quantity: Decimal | None = None
    leg_quantities: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _quantity(self.quantity, "quantity"))
        object.__setattr__(
            self,
            "leg_quantities",
            {str(k): _quantity(v, f"leg_quantities[{k}]") for k, v in self.leg_quantities.items()},
        )

    def quantity_for(self, leg: SwapLegSpec) -> Decimal | None:
        """Quantity of ``leg`` in this period: leg entry, then period quantity, then the leg default."""
        named = self.leg_quantities.get(str(leg.leg_id))
        if named is not None:
            return named
        if self.quantity is not None:
            return self.quantity
        return leg.quantity


def _quantity(value: Any, name: str) -> Decimal:
    q = _exact_decimal(value, name)
    if q < Decimal(0):
        raise ValueError(f"{name} must be >= 0 (got {q})")
    return q


def _unique_periods(periods: Sequence[SwapPeriodSpec], owner: str) -> tuple[SwapPeriodSpec, ...]:
    periods_t = tuple(periods)
    seen: set[str] = set()
    for p in periods_t:
        if not isinstance(p, SwapPeriodSpec):
            raise TypeError("periods must contain SwapPeriodSpec instances")
        if p.period_id in seen:
            raise ValueError(f"Duplicate period_id {p.period_id!r} in {owner}")
        seen.add(p.period_id)
    return periods_t


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapCashFlowSpec:
    """Multi-leg, multi-period commodity swap cashflow specification.

    ``periods`` are shared by every leg that does not declare its own. ``netting_agreement_id``
    names the agreement under which same-date, same-currency, same-party amounts may be netted;
    groups under different agreements are never combined.
    """

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    category: SwapCategory
    legs: Sequence[SwapLegSpec]
    periods: Sequence[SwapPeriodSpec] = ()
    obligation_id: ObligationId | str | None = None
    netting_agreement_id: str | None = None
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
        object.__setattr__(self, "periods", _unique_periods(self.periods, "shared periods"))
        for leg in legs_t:
            if not self.periods_for(leg):
                raise ValueError(
                    f"Swap leg {leg.leg_id} has no periods: give it its own or give the swap shared periods"
                )
        if self.netting_agreement_id is not None:
            object.__setattr__(self, "netting_agreement_id", _text(self.netting_agreement_id, "netting_agreement_id"))

    def periods_for(self, leg: SwapLegSpec) -> tuple[SwapPeriodSpec, ...]:
        """Calculation periods of ``leg``: its own when declared, otherwise the shared ones."""
        return tuple(leg.periods) if leg.periods is not None else tuple(self.periods)

    def leg(self, leg_id: LegId | str) -> SwapLegSpec:
        for leg in self.legs:
            if str(leg.leg_id) == str(leg_id):
                return leg
        raise ValueError(f"Swap {self.instrument_id} has no leg {leg_id!r} (unknown leg)")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapNettingGroup:
    """Leg cash flows sharing payment date, currency, party pair and netting agreement.

    A group is payable only when every leg in it is resolved. Until then its resolved legs are
    information (``known_gross``), never a payment.
    """

    payment_date: date | None
    currency: CurrencyCode
    parties: tuple[str, str]
    netting_agreement_id: str | None
    leg_cashflows: tuple[CashFlow, ...]
    net_cashflow_id: CashFlowId

    @property
    def missing_leg_cashflow_ids(self) -> tuple[str, ...]:
        return tuple(str(cf.cashflow_id) for cf in self.leg_cashflows if not cf.is_resolved)

    @property
    def payable(self) -> bool:
        return not self.missing_leg_cashflow_ids

    @property
    def known_gross(self) -> dict[str, Decimal]:
        """Resolved leg amounts, signed from the perspective the swap was generated for."""
        return {
            str(cf.cashflow_id): cf.signed_amount
            for cf in self.leg_cashflows
            if cf.is_resolved and cf.signed_amount is not None
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapSettlementResult:
    """Swap settlement output retaining per-leg gross obligations alongside optional netted settlements.

    ``net_cashflows`` holds only payable settlements when netting is on. Groups waiting for an
    unresolved leg are in ``pending_netting_groups`` and are not in ``net_cashflows``.
    """

    category: SwapCategory
    leg_cashflows: tuple[CashFlow, ...]
    net_cashflows: tuple[CashFlow, ...]
    pending_netting_groups: tuple[SwapNettingGroup, ...] = ()
    netting_groups: tuple[SwapNettingGroup, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapCorrection:
    """A revised leg amount for a named, already-settled period, with the adjustment it causes."""

    period_id: str
    leg_id: LegId
    original: CashFlow
    revised: CashFlow
    adjustment: CashFlow


def _leg_cashflow_id(spec: SwapCashFlowSpec, leg: SwapLegSpec, period: SwapPeriodSpec) -> str:
    return f"{spec.cashflow_id_prefix}-{period.period_id}-{leg.leg_id}"


def _evaluate_leg_period(
    spec: SwapCashFlowSpec,
    leg: SwapLegSpec,
    period: SwapPeriodSpec,
    *,
    perspective_party: PartyReference | str | None,
    cashflow_id: str | None = None,
) -> CashFlow:
    cf_id = cashflow_id or _leg_cashflow_id(spec, leg, period)
    ccy = CurrencyCode(str(leg.currency))
    quantity = period.quantity_for(leg)
    quantity_key = leg.quantity_key if quantity is None else None
    if leg.payoff is None and quantity is None and quantity_key is None:
        raise ValueError(
            f"Swap leg {leg.leg_id} has no quantity for period {period.period_id}: give the period a "
            "quantity or leg_quantities entry, or the leg a quantity or quantity_key"
        )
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
        if quantity is not None:
            payoff = FixedPayoff(
                payoff_id=f"payoff:swap:fixed:{cf_id}",
                amount=leg.fixed_price,
                contract_multiplier=quantity,
                currency=str(ccy),
            )
            res = payoff.evaluate(ctx)
        else:
            assert leg.quantity_key is not None
            payoff = FloatingPayoff(
                payoff_id=f"payoff:swap:fixed_vol:{cf_id}",
                reference_price_key=leg.quantity_key,
                quantity=Decimal(1),
                participation_factor=leg.fixed_price,
                currency=str(ccy),
            )
            res = payoff.evaluate(ctx)
        formula = "C_leg = Q * K"
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="swap_fixed_leg", currency=str(ccy))
    else:
        assert leg.floating_reference_key is not None
        if leg.multiplier != Decimal(1) or leg.differential != Decimal(0):
            payoff = IndexedLinearPayoff(
                payoff_id=f"payoff:swap:indexed:{cf_id}",
                components=(IndexComponentSpec(index_key=leg.floating_reference_key, weight=leg.multiplier),),
                quantity=quantity,
                quantity_reference=quantity_key,
                spread=leg.differential,
                strike_price=Decimal(0),
                currency=str(ccy),
            )
            formula = "C_leg = Q * (a * S_bar + b)"
        else:
            payoff = FloatingPayoff(
                payoff_id=f"payoff:swap:float:{cf_id}",
                reference_price_key=leg.floating_reference_key,
                quantity=quantity,
                quantity_reference=quantity_key,
                currency=str(ccy),
            )
            formula = "C_leg = Q * S_bar"
        res = payoff.evaluate(ctx)
        ref = PayoffReference(payoff_id=str(payoff.payoff_id), payoff_type="swap_floating_leg", currency=str(ccy))

    attrs = dict(spec.metadata.attributes)
    attrs["swap_category"] = spec.category.value
    attrs["period_id"] = period.period_id
    if quantity is not None:
        attrs["period_quantity"] = str(quantity)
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


def _perspective_ref(
    perspective_party: PartyReference | str | None, parties: Mapping[str, PartyReference], default: PartyReference
) -> PartyReference:
    if isinstance(perspective_party, PartyReference):
        return perspective_party
    if perspective_party is None:
        return default
    return parties.get(str(perspective_party), default)


def _group_legs(
    spec: SwapCashFlowSpec, evaluated: Sequence[tuple[CashFlow, SwapLegSpec]]
) -> tuple[SwapNettingGroup, ...]:
    """Bucket leg cash flows by payment date, currency, party pair and agreement, in first-seen order."""
    buckets: dict[tuple[Any, ...], list[CashFlow]] = {}
    for cf, leg in evaluated:
        a, b = sorted((leg.payer.party_id, leg.receiver.party_id))
        key = (cf.payment_date, str(cf.currency), a, b, spec.netting_agreement_id)
        buckets.setdefault(key, []).append(cf)
    groups = []
    for (p_date, ccy, a, b, agreement), flows in buckets.items():
        net_id = f"{spec.cashflow_id_prefix}-NET-{p_date.isoformat() if p_date else 'UNDATED'}-{ccy}-{a}-{b}"
        if agreement:
            net_id += f"-{agreement}"
        groups.append(
            SwapNettingGroup(
                payment_date=p_date,
                currency=CurrencyCode(ccy),
                parties=(a, b),
                netting_agreement_id=agreement,
                leg_cashflows=tuple(flows),
                net_cashflow_id=CashFlowId(net_id),
            )
        )
    return tuple(groups)


def _net_group(
    spec: SwapCashFlowSpec,
    group: SwapNettingGroup,
    party_refs: Mapping[str, PartyReference],
    *,
    perspective_party: PartyReference | str | None,
) -> CashFlow:
    """Net a payable group into one settlement listing every leg amount it contains."""
    flows = group.leg_cashflows
    if len(flows) == 1:
        return flows[0]
    party_a = party_refs[group.parties[0]]
    party_b = party_refs[group.parties[1]]
    ccy = group.currency

    # Net signed amount from party_a's perspective (positive => party_b pays party_a).
    net_for_a = sum((cf.signed_amount_for_party(party_a) or Decimal(0) for cf in flows), Decimal(0))
    obl = resolve_signed_obligation(net_for_a, str(ccy), nominal_payer=party_b, nominal_receiver=party_a)
    persp_ref = _perspective_ref(perspective_party, party_refs, party_a)

    comps = tuple(
        CashFlowComponent(
            component_id=str(cf.cashflow_id),
            kind=CashFlowComponentKind.BASE_AMOUNT,
            amount=cf.amount.value or Decimal(0),
            currency=ccy,
            direction=cf.direction_for_party(persp_ref),
            description=f"Swap leg {cf.leg_id} period {cf.metadata.attributes.get('period_id')}",
            reference_id=str(cf.cashflow_id),
        )
        for cf in flows
    )
    if obl.magnitude == Decimal(0):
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

    period_ids = tuple(dict.fromkeys(str(cf.metadata.attributes.get("period_id")) for cf in flows))
    attrs = dict(spec.metadata.attributes)
    attrs["swap_category"] = spec.category.value
    attrs["period_ids"] = period_ids
    if len(period_ids) == 1:
        attrs["period_id"] = period_ids[0]
    attrs["netted_leg_cashflow_ids"] = tuple(str(cf.cashflow_id) for cf in flows)
    attrs["netting_parties"] = group.parties
    if group.netting_agreement_id is not None:
        attrs["netting_agreement_id"] = group.netting_agreement_id

    determinations = [cf.determination_date for cf in flows if cf.determination_date is not None]
    starts = [cf.accrual_start for cf in flows if cf.accrual_start is not None]
    ends = [cf.accrual_end for cf in flows if cf.accrual_end is not None]
    return CashFlow(
        cashflow_id=group.net_cashflow_id,
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=CashFlowType.SWAP_SETTLEMENT,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp_ref),
        payment_date=group.payment_date,
        determination_date=max(determinations) if determinations else None,
        accrual_start=min(starts) if starts else None,
        accrual_end=max(ends) if ends else None,
        payer=obl.payer,
        receiver=obl.receiver,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        components=comps,
        metadata=replace(spec.metadata, attributes=attrs),
    )


def generate_swap_cashflows(
    spec: SwapCashFlowSpec,
    *,
    net_matching_legs: bool = True,
    perspective_party: PartyReference | str | None = None,
) -> SwapSettlementResult:
    """Generate gross per-leg obligations, then net them by payment date, currency, parties and agreement.

    Each leg is evaluated over its own periods and never sees the other legs. Netting spans periods
    and legs, so legs of different frequencies net on a shared payment date. A netting group is held
    back, with no settlement in ``net_cashflows``, until every leg in it is resolved. With
    ``net_matching_legs=False`` the gross leg cash flows are returned as the settlements.
    """
    if not isinstance(spec, SwapCashFlowSpec):
        raise TypeError(f"Expected SwapCashFlowSpec, got {type(spec).__name__}")

    evaluated: list[tuple[CashFlow, SwapLegSpec]] = [
        (_evaluate_leg_period(spec, leg, period, perspective_party=perspective_party), leg)
        for leg in spec.legs
        for period in spec.periods_for(leg)
    ]
    if spec.periods and all(leg.periods is None for leg in spec.legs):
        # Shared periods only: keep the historical period-major order of the leg cash flows.
        order = {p.period_id: i for i, p in enumerate(spec.periods)}
        evaluated.sort(key=lambda pair: order[str(pair[0].metadata.attributes["period_id"])])
    leg_flows = tuple(cf for cf, _ in evaluated)

    if not net_matching_legs:
        return SwapSettlementResult(category=spec.category, leg_cashflows=leg_flows, net_cashflows=leg_flows)

    party_refs: dict[str, PartyReference] = {}
    for leg in spec.legs:
        party_refs.setdefault(leg.payer.party_id, leg.payer)
        party_refs.setdefault(leg.receiver.party_id, leg.receiver)

    groups = _group_legs(spec, evaluated)
    net_flows = tuple(
        _net_group(spec, g, party_refs, perspective_party=perspective_party) for g in groups if g.payable
    )
    return SwapSettlementResult(
        category=spec.category,
        leg_cashflows=leg_flows,
        net_cashflows=net_flows,
        pending_netting_groups=tuple(g for g in groups if not g.payable),
        netting_groups=groups,
    )


def correct_swap_period(
    spec: SwapCashFlowSpec,
    result: SwapSettlementResult,
    *,
    period_id: str,
    leg_id: LegId | str,
    revised_observations: Mapping[str, Any],
    payment_date: date,
    prior_settled_amount: Decimal | None = None,
    revision_reason: str | None = None,
    perspective_party: PartyReference | str | None = None,
) -> SwapCorrection:
    """Recalculate one settled leg period after a benchmark revision and issue the difference.

    The correction names its period, as the futures engine does. An unknown period or leg, a period
    that was never resolved, or a ``prior_settled_amount`` that differs from the amount actually
    generated is refused. Swap periods do not chain prices, so no other period is adjusted. The
    original record is kept; the revised record and the adjustment link back to it.
    """
    leg = spec.leg(leg_id)
    period = next((p for p in spec.periods_for(leg) if p.period_id == period_id), None)
    if period is None:
        raise ValueError(f"Swap leg {leg.leg_id} has no period {period_id!r} (unknown period)")
    original_id = _leg_cashflow_id(spec, leg, period)
    original = next((cf for cf in result.leg_cashflows if str(cf.cashflow_id) == original_id), None)
    if original is None:
        raise ValueError(f"{original_id} is not in the settlement result being corrected")
    if not original.is_resolved or original.amount.value is None:
        raise ValueError(f"{original_id} was not resolved, so nothing was settled to correct")
    if prior_settled_amount is not None and _exact_decimal(prior_settled_amount, "prior_settled_amount") != original.amount.value:
        raise ValueError(
            f"prior settled amount {prior_settled_amount} does not match {original_id} "
            f"({original.amount.value}); refusing to correct against a stale amount"
        )

    revised_period = replace(
        period, observations={**period.observations, **revised_observations}, payoff_context=None
    )
    revised = _evaluate_leg_period(
        spec, leg, revised_period, perspective_party=perspective_party, cashflow_id=f"{original_id}-REVISED"
    )
    if not revised.is_resolved:
        raise ValueError(f"Revised observations leave {original_id} unresolved")

    ccy = CurrencyCode(str(leg.currency))
    delta = (revised.signed_amount_for_party(leg.receiver) or Decimal(0)) - (
        original.signed_amount_for_party(leg.receiver) or Decimal(0)
    )
    obl = resolve_signed_obligation(delta, str(ccy), nominal_payer=leg.payer, nominal_receiver=leg.receiver)
    persp_ref = _perspective_ref(
        perspective_party, {leg.payer.party_id: leg.payer, leg.receiver.party_id: leg.receiver}, leg.receiver
    )
    if obl.magnitude == Decimal(0):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy, reason="revision_unchanged", precision_policy=spec.precision_policy, provenance=spec.provenance
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="adjustment = revised_leg_amount - original_leg_amount",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    attrs = dict(spec.metadata.attributes)
    attrs.update(
        swap_category=spec.category.value,
        corrects_period_id=period.period_id,
        prior_cashflow_id=original_id,
        revised_cashflow_id=str(revised.cashflow_id),
        original_amount=str(original.amount.value),
        revised_amount=str(revised.amount.value),
    )
    if revision_reason is not None:
        attrs["revision_reason"] = revision_reason
    adjustment = CashFlow(
        cashflow_id=CashFlowId(f"{original_id}-ADJ-{payment_date.isoformat()}"),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=CashFlowType.ADJUSTMENT,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp_ref),
        payment_date=payment_date,
        determination_date=period.determination_date,
        accrual_start=period.accrual_start,
        accrual_end=period.accrual_end,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=leg.leg_id,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT,
        status=CashFlowStatus.CONFIRMED,
        state=CashFlowState(calculation_status=CalculationStatus.DETERMINED),
        metadata=replace(spec.metadata, attributes=attrs),
    )
    return SwapCorrection(
        period_id=period.period_id, leg_id=leg.leg_id, original=original, revised=revised, adjustment=adjustment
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

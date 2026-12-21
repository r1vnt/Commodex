"""Fixed, variable, tiered, minimum, and maximum contractual fees and shared charge calculation engine."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    AnyCashFlowAmount,
    KnownAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import direction_for_party
from ..enums import (
    CashFlowComponentKind,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
    NettingEligibility,
    SettlementMethod,
)
from ..identifiers import (
    AgreementId,
    CashFlowId,
    ClearingHouseId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    InvoiceId,
    LegId,
    LocationId,
    ObligationId,
    TradeId,
    VenueId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import AgreementReference, InvoiceReference, PartyReference

__all__ = (
    "ChargeCalculationBasis",
    "ChargeRateKind",
    "FeeTier",
    "TierAllocation",
    "ChargeCalculationRule",
    "ChargeEvaluation",
    "FeeSpec",
    "FeeOutcome",
    "evaluate_charge_rule",
    "build_fee_cashflow",
)

_ZERO = Decimal("0")
_BPS_DIVISOR = Decimal("10000")


class ChargeCalculationBasis(StrEnum):
    """Contractual basis on which a fee, commission, tax, duty, penalty, discount, or rebate is computed."""

    FIXED_AMOUNT = "fixed_amount"
    TRANSACTION_QUANTITY = "transaction_quantity"
    CONTRACT_COUNT = "contract_count"
    MONETARY_NOTIONAL = "monetary_notional"
    GROSS_CONSIDERATION = "gross_consideration"
    NET_CONSIDERATION = "net_consideration"
    DELIVERED_QUANTITY = "delivered_quantity"
    STORAGE_DURATION = "storage_duration"
    TRANSPORTATION_DISTANCE = "transportation_distance"
    OUTSTANDING_PRINCIPAL = "outstanding_principal"
    TRADING_VOLUME = "trading_volume"
    PERCENTAGE_RATE = "percentage_rate"
    FIXED_THRESHOLD = "fixed_threshold"


class ChargeRateKind(StrEnum):
    """Mathematical structure mapping a calculation basis value to a monetary charge."""

    FIXED = "fixed"
    PER_UNIT = "per_unit"
    PERCENTAGE = "percentage"
    BPS = "bps"
    FIXED_PLUS_PER_UNIT = "fixed_plus_per_unit"
    FIXED_PLUS_PERCENTAGE = "fixed_plus_percentage"
    TIERED_MARGINAL = "tiered_marginal"
    TIERED_CLIFF = "tiered_cliff"
    THRESHOLD_EXCESS = "threshold_excess"
    THRESHOLD_FLAT = "threshold_flat"


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeTier:
    """Single band in a marginal (progressive) or cliff (slab) tiered charge schedule."""

    lower_bound: Decimal
    upper_bound: Decimal | None = None
    rate: Decimal = _ZERO
    fixed_amount: Decimal = _ZERO
    rate_kind: ChargeRateKind = ChargeRateKind.PER_UNIT
    label: str | None = None

    def __post_init__(self) -> None:
        lb = _exact_decimal(self.lower_bound, "FeeTier.lower_bound")
        if lb < _ZERO:
            raise ValueError("FeeTier.lower_bound must be >= 0")
        ub: Decimal | None = None
        if self.upper_bound is not None:
            ub = _exact_decimal(self.upper_bound, "FeeTier.upper_bound")
            if ub <= lb:
                raise ValueError("FeeTier.upper_bound must be strictly greater than lower_bound")
        rt = _exact_decimal(self.rate, "FeeTier.rate")
        fa = _exact_decimal(self.fixed_amount, "FeeTier.fixed_amount")
        if rt < _ZERO or fa < _ZERO:
            raise ValueError("FeeTier.rate and fixed_amount must be >= 0")
        rk = self.rate_kind if isinstance(self.rate_kind, ChargeRateKind) else ChargeRateKind(str(self.rate_kind))
        if rk not in {
            ChargeRateKind.FIXED,
            ChargeRateKind.PER_UNIT,
            ChargeRateKind.PERCENTAGE,
            ChargeRateKind.BPS,
            ChargeRateKind.FIXED_PLUS_PER_UNIT,
            ChargeRateKind.FIXED_PLUS_PERCENTAGE,
        }:
            raise ValueError(f"Unsupported tier rate_kind: {rk.value!r}")
        object.__setattr__(self, "lower_bound", lb)
        object.__setattr__(self, "upper_bound", ub)
        object.__setattr__(self, "rate", rt)
        object.__setattr__(self, "fixed_amount", fa)
        object.__setattr__(self, "rate_kind", rk)


@dataclass(frozen=True, slots=True, kw_only=True)
class TierAllocation:
    """Audit record of a single tier's contribution to a tiered charge calculation."""

    tier_index: int
    label: str | None
    lower_bound: Decimal
    upper_bound: Decimal | None
    applicable_quantity: Decimal
    rate: Decimal
    fixed_amount: Decimal
    amount: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class ChargeCalculationRule:
    """Reusable declarative rule for fixed, variable, tiered, threshold, min, and max charges."""

    basis: ChargeCalculationBasis
    rate_kind: ChargeRateKind
    fixed_amount: Decimal = _ZERO
    rate: Decimal = _ZERO
    tiers: tuple[FeeTier, ...] = ()
    threshold: Decimal | None = None
    threshold_inclusive: bool = False
    minimum_charge: Decimal | None = None
    maximum_charge: Decimal | None = None
    basis_unit: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        b = self.basis if isinstance(self.basis, ChargeCalculationBasis) else ChargeCalculationBasis(str(self.basis))
        rk = self.rate_kind if isinstance(self.rate_kind, ChargeRateKind) else ChargeRateKind(str(self.rate_kind))
        fa = _exact_decimal(self.fixed_amount, "ChargeCalculationRule.fixed_amount")
        rt = _exact_decimal(self.rate, "ChargeCalculationRule.rate")
        if fa < _ZERO or rt < _ZERO:
            raise ValueError("fixed_amount and rate must be >= 0")

        th: Decimal | None = None
        if self.threshold is not None:
            th = _exact_decimal(self.threshold, "ChargeCalculationRule.threshold")
            if th < _ZERO:
                raise ValueError("threshold must be >= 0")
        if rk in {ChargeRateKind.THRESHOLD_EXCESS, ChargeRateKind.THRESHOLD_FLAT} and th is None:
            raise ValueError(f"rate_kind={rk.value!r} requires an explicit threshold")

        min_c: Decimal | None = None
        max_c: Decimal | None = None
        if self.minimum_charge is not None:
            min_c = _exact_decimal(self.minimum_charge, "ChargeCalculationRule.minimum_charge")
            if min_c < _ZERO:
                raise ValueError("minimum_charge must be >= 0")
        if self.maximum_charge is not None:
            max_c = _exact_decimal(self.maximum_charge, "ChargeCalculationRule.maximum_charge")
            if max_c < _ZERO:
                raise ValueError("maximum_charge must be >= 0")
        if min_c is not None and max_c is not None and max_c < min_c:
            raise ValueError("maximum_charge cannot be less than minimum_charge")

        tiers = tuple(self.tiers)
        if rk in {ChargeRateKind.TIERED_MARGINAL, ChargeRateKind.TIERED_CLIFF}:
            if not tiers:
                raise ValueError(f"rate_kind={rk.value!r} requires at least one FeeTier")
            prev_upper: Decimal | None = None
            for idx, tier in enumerate(tiers):
                if not isinstance(tier, FeeTier):
                    raise TypeError(f"Expected FeeTier at index {idx}, got {type(tier).__name__}")
                if idx > 0:
                    if prev_upper is None:
                        raise ValueError("Only the final FeeTier may have upper_bound=None")
                    if tier.lower_bound < prev_upper:
                        raise ValueError(
                            f"FeeTier {idx} lower_bound ({tier.lower_bound}) overlaps prior upper_bound ({prev_upper})"
                        )
                prev_upper = tier.upper_bound

        object.__setattr__(self, "basis", b)
        object.__setattr__(self, "rate_kind", rk)
        object.__setattr__(self, "fixed_amount", fa)
        object.__setattr__(self, "rate", rt)
        object.__setattr__(self, "tiers", tiers)
        object.__setattr__(self, "threshold", th)
        object.__setattr__(self, "minimum_charge", min_c)
        object.__setattr__(self, "maximum_charge", max_c)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChargeEvaluation:
    """Deterministic evaluation result for a :class:`ChargeCalculationRule`."""

    rule: ChargeCalculationRule
    basis_value: Decimal | None
    resolved: bool
    raw_amount: Decimal | None
    final_amount: Decimal | None
    minimum_applied: bool = False
    maximum_applied: bool = False
    tier_allocations: tuple[TierAllocation, ...] = ()
    unresolved_reason: str | None = None


def _apply_tier_formula(tier: FeeTier, quantity: Decimal) -> Decimal:
    if tier.rate_kind is ChargeRateKind.FIXED:
        return tier.fixed_amount
    if tier.rate_kind is ChargeRateKind.PER_UNIT:
        return quantity * tier.rate
    if tier.rate_kind is ChargeRateKind.PERCENTAGE:
        return quantity * tier.rate
    if tier.rate_kind is ChargeRateKind.BPS:
        return (quantity * tier.rate) / _BPS_DIVISOR
    if tier.rate_kind is ChargeRateKind.FIXED_PLUS_PER_UNIT:
        return tier.fixed_amount + (quantity * tier.rate)
    if tier.rate_kind is ChargeRateKind.FIXED_PLUS_PERCENTAGE:
        return tier.fixed_amount + (quantity * tier.rate)
    raise ValueError(f"Unsupported tier rate_kind: {tier.rate_kind!r}")


def evaluate_charge_rule(
    rule: ChargeCalculationRule,
    basis_value: Decimal | None = None,
) -> ChargeEvaluation:
    """Evaluate a :class:`ChargeCalculationRule` against an optional basis value without silent zeroing."""
    if not isinstance(rule, ChargeCalculationRule):
        raise TypeError(f"Expected ChargeCalculationRule, got {type(rule).__name__}")

    rk = rule.rate_kind
    if rk is ChargeRateKind.FIXED:
        raw = rule.fixed_amount
        allocations: tuple[TierAllocation, ...] = ()
        val: Decimal | None = (
            _exact_decimal(basis_value, "basis_value") if basis_value is not None else None
        )
    else:
        if basis_value is None:
            return ChargeEvaluation(
                rule=rule,
                basis_value=None,
                resolved=False,
                raw_amount=None,
                final_amount=None,
                unresolved_reason=f"Missing required charge basis value for {rule.basis.value}",
            )
        val = _exact_decimal(basis_value, "basis_value")
        if val < _ZERO:
            raise ValueError(f"basis_value for {rule.basis.value} must be >= 0, got {val}")

        allocations = ()
        if rk is ChargeRateKind.PER_UNIT or rk is ChargeRateKind.PERCENTAGE:
            raw = val * rule.rate
        elif rk is ChargeRateKind.BPS:
            raw = (val * rule.rate) / _BPS_DIVISOR
        elif rk in {ChargeRateKind.FIXED_PLUS_PER_UNIT, ChargeRateKind.FIXED_PLUS_PERCENTAGE}:
            raw = rule.fixed_amount + (val * rule.rate)
        elif rk is ChargeRateKind.THRESHOLD_EXCESS:
            assert rule.threshold is not None
            excess = max(val - rule.threshold, _ZERO)
            raw = excess * rule.rate
        elif rk is ChargeRateKind.THRESHOLD_FLAT:
            assert rule.threshold is not None
            triggered = val >= rule.threshold if rule.threshold_inclusive else val > rule.threshold
            raw = rule.fixed_amount if triggered else _ZERO
        elif rk is ChargeRateKind.TIERED_MARGINAL:
            alloc_list: list[TierAllocation] = []
            raw = _ZERO
            for idx, tier in enumerate(rule.tiers):
                if val <= tier.lower_bound:
                    continue
                upper = val if tier.upper_bound is None else min(val, tier.upper_bound)
                slice_qty = max(upper - tier.lower_bound, _ZERO)
                if slice_qty == _ZERO:
                    continue
                slice_amt = _apply_tier_formula(tier, slice_qty)
                raw += slice_amt
                alloc_list.append(
                    TierAllocation(
                        tier_index=idx,
                        label=tier.label,
                        lower_bound=tier.lower_bound,
                        upper_bound=tier.upper_bound,
                        applicable_quantity=slice_qty,
                        rate=tier.rate,
                        fixed_amount=tier.fixed_amount,
                        amount=slice_amt,
                    )
                )
            allocations = tuple(alloc_list)
        elif rk is ChargeRateKind.TIERED_CLIFF:
            selected_idx: int | None = None
            selected_tier: FeeTier | None = None
            for idx, tier in enumerate(rule.tiers):
                within_lower = val >= tier.lower_bound
                within_upper = True if tier.upper_bound is None else val <= tier.upper_bound
                if within_lower and within_upper:
                    selected_idx = idx
                    selected_tier = tier
                    break
            if selected_tier is None or selected_idx is None:
                raw = _ZERO
            else:
                raw = _apply_tier_formula(selected_tier, val)
                allocations = (
                    TierAllocation(
                        tier_index=selected_idx,
                        label=selected_tier.label,
                        lower_bound=selected_tier.lower_bound,
                        upper_bound=selected_tier.upper_bound,
                        applicable_quantity=val,
                        rate=selected_tier.rate,
                        fixed_amount=selected_tier.fixed_amount,
                        amount=raw,
                    ),
                )
        else:  # pragma: no cover - exhaustive enum
            raise ValueError(f"Unsupported ChargeRateKind: {rk!r}")

    final = raw
    min_applied = False
    max_applied = False
    if rule.minimum_charge is not None and final < rule.minimum_charge:
        final = rule.minimum_charge
        min_applied = True
    if rule.maximum_charge is not None and final > rule.maximum_charge:
        final = rule.maximum_charge
        max_applied = True

    return ChargeEvaluation(
        rule=rule,
        basis_value=val,
        resolved=True,
        raw_amount=raw,
        final_amount=final,
        minimum_applied=min_applied,
        maximum_applied=max_applied,
        tier_allocations=allocations,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeSpec:
    """Contractual specification for a generic fixed, variable, tiered, or bounded fee."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    rule: ChargeCalculationRule
    basis_value: Decimal | None = None
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    cashflow_type: CashFlowType | CustomCashFlowType = CashFlowType.FEE
    economic_purpose: EconomicPurpose = EconomicPurpose.SERVICE_CHARGE
    component_kind: CashFlowComponentKind = CashFlowComponentKind.FEE
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.ELIGIBLE
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    venue_id: VenueId | str | None = None
    clearing_house_id: ClearingHouseId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeOutcome:
    """Result of evaluating a :class:`FeeSpec`, preserving audit trail and resulting cashflow."""

    evaluation: ChargeEvaluation
    cashflow: CashFlow


def _enrich_metadata(
    base: CashFlowMetadata,
    *,
    attributes: dict[str, object],
    settlement_method: SettlementMethod | None = None,
    netting_eligibility: NettingEligibility | None = None,
    trade_id: TradeId | str | None = None,
    contract_id: ContractId | str | None = None,
    agreement_id: AgreementId | str | None = None,
    commodity_id: CommodityId | str | None = None,
    venue_id: VenueId | str | None = None,
    clearing_house_id: ClearingHouseId | str | None = None,
    location_id: LocationId | str | None = None,
    invoice_id: InvoiceId | str | None = None,
) -> CashFlowMetadata:
    merged_attrs = {**dict(base.attributes), **attributes}
    if contract_id is not None:
        merged_attrs["contract_id"] = str(contract_id)
    kwargs: dict[str, object] = {"attributes": merged_attrs}
    if settlement_method is not None:
        kwargs["settlement_method"] = settlement_method
    if netting_eligibility is not None:
        kwargs["netting_eligibility"] = netting_eligibility
    if trade_id is not None:
        kwargs["trade_id"] = trade_id
    if commodity_id is not None:
        kwargs["commodity_id"] = commodity_id
    if venue_id is not None:
        kwargs["settlement_venue_id"] = venue_id
    if clearing_house_id is not None:
        kwargs["clearing_house_id"] = clearing_house_id
    if location_id is not None:
        kwargs["delivery_location_id"] = location_id
    if agreement_id is not None:
        kwargs["agreement_reference"] = AgreementReference(
            agreement_id=agreement_id if isinstance(agreement_id, AgreementId) else AgreementId(str(agreement_id))
        )
    if invoice_id is not None:
        kwargs["invoice_reference"] = InvoiceReference(
            invoice_id=invoice_id if isinstance(invoice_id, InvoiceId) else InvoiceId(str(invoice_id))
        )
    return replace(base, **kwargs)  # type: ignore[arg-type]


def _build_amount_and_components(
    *,
    evaluation: ChargeEvaluation,
    currency: CurrencyCode | str,
    direction: CashFlowDirection,
    component_kind: CashFlowComponentKind,
    precision_policy: AmountPrecisionPolicy | None,
    provenance: AmountProvenance | None,
    label_prefix: str = "charge",
) -> tuple[AnyCashFlowAmount, CashFlowStatus, tuple[CashFlowComponent, ...]]:
    curr = CurrencyCode(currency) if not isinstance(currency, CurrencyCode) else currency
    if not evaluation.resolved or evaluation.final_amount is None:
        return (
            UnresolvedAmount(
                currency=curr,
                outstanding_inputs=(evaluation.rule.basis.value,),
                unresolved_reason=evaluation.unresolved_reason or "Missing required charge calculation input",
                precision_policy=precision_policy,
                provenance=provenance,
            ),
            CashFlowStatus.UNRESOLVED,
            (),
        )

    final_val = evaluation.final_amount
    if final_val == _ZERO:
        amount: AnyCashFlowAmount = ZeroAmount(
            currency=curr,
            precision_policy=precision_policy,
            provenance=provenance,
        )
    else:
        amount = KnownAmount(
            value=final_val,
            currency=curr,
            precision_policy=precision_policy,
            provenance=provenance,
        )

    components: list[CashFlowComponent] = []
    if evaluation.tier_allocations:
        for alloc in evaluation.tier_allocations:
            components.append(
                CashFlowComponent(
                    component_id=f"{label_prefix}-tier-{alloc.tier_index}",
                    kind=component_kind,
                    amount=alloc.amount,
                    currency=curr,
                    direction=direction,
                    description=alloc.label or f"Tier {alloc.tier_index} ({alloc.lower_bound}..{alloc.upper_bound})",
                    attributes={
                        "quantity": str(alloc.applicable_quantity),
                        "rate": str(alloc.rate),
                    },
                )
            )
    elif evaluation.raw_amount is not None and (evaluation.minimum_applied or evaluation.maximum_applied):
        raw_attrs: dict[str, str] = {}
        if evaluation.basis_value is not None:
            raw_attrs["quantity"] = str(evaluation.basis_value)
        if evaluation.rule.rate != _ZERO:
            raw_attrs["rate"] = str(evaluation.rule.rate)
        components.append(
            CashFlowComponent(
                component_id=f"{label_prefix}-raw",
                kind=component_kind,
                amount=evaluation.raw_amount,
                currency=curr,
                direction=direction,
                description=f"Uncapped {evaluation.rule.basis.value} charge",
                attributes=raw_attrs,
            )
        )

    if evaluation.raw_amount is not None and evaluation.minimum_applied:
        delta = final_val - evaluation.raw_amount
        components.append(
            CashFlowComponent(
                component_id=f"{label_prefix}-min-adjustment",
                kind=CashFlowComponentKind.CUSTOM,
                amount=abs(delta),
                currency=curr,
                direction=direction if delta >= _ZERO else direction.reversed(),
                description="Minimum charge floor adjustment",
            )
        )
    if evaluation.raw_amount is not None and evaluation.maximum_applied:
        delta = final_val - evaluation.raw_amount
        components.append(
            CashFlowComponent(
                component_id=f"{label_prefix}-max-adjustment",
                kind=CashFlowComponentKind.CUSTOM,
                amount=abs(delta),
                currency=curr,
                direction=direction if delta >= _ZERO else direction.reversed(),
                description="Maximum charge cap adjustment",
            )
        )

    return amount, CashFlowStatus.CONFIRMED, tuple(components)


def build_fee_cashflow(
    spec: FeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> FeeOutcome:
    """Evaluate a :class:`FeeSpec` and build its immutable :class:`CashFlow`."""
    if not isinstance(spec, FeeSpec):
        raise TypeError(f"Expected FeeSpec, got {type(spec).__name__}")

    evaluation = evaluate_charge_rule(spec.rule, spec.basis_value)
    perspective = perspective_party if perspective_party is not None else spec.payer
    direction = direction_for_party(perspective, payer=spec.payer, receiver=spec.receiver)
    amount, status, components = _build_amount_and_components(
        evaluation=evaluation,
        currency=spec.currency,
        direction=direction,
        component_kind=spec.component_kind,
        precision_policy=spec.precision_policy,
        provenance=spec.provenance,
        label_prefix="fee",
    )

    attrs: dict[str, object] = {
        "charge_basis": spec.rule.basis.value,
        "charge_rate_kind": spec.rule.rate_kind.value,
        "minimum_applied": evaluation.minimum_applied,
        "maximum_applied": evaluation.maximum_applied,
    }
    if spec.rule.basis_unit is not None:
        attrs["basis_unit"] = spec.rule.basis_unit
    if evaluation.basis_value is not None:
        attrs["basis_value"] = str(evaluation.basis_value)

    meta = _enrich_metadata(
        spec.metadata,
        attributes=attrs,
        settlement_method=spec.settlement_method,
        netting_eligibility=spec.netting_eligibility,
        trade_id=spec.trade_id,
        contract_id=spec.contract_id,
        agreement_id=spec.agreement_id,
        commodity_id=spec.commodity_id,
        venue_id=spec.venue_id,
        clearing_house_id=spec.clearing_house_id,
    )
    cf = CashFlow(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=spec.cashflow_type,
        economic_purpose=spec.economic_purpose,
        amount=amount,
        currency=spec.currency,
        direction=direction,
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
        status=status,
        payer=spec.payer,
        receiver=spec.receiver,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=components,
        metadata=meta,
    )
    return FeeOutcome(evaluation=evaluation, cashflow=cf)

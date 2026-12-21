"""Configurable contract-supplied physical quality and assay monetary adjustments (Section 8.2).

Zero commercial adjustment tables are hardcoded: all reference specs, deadbands, tiers,
energy ratios, and payable-metal schedules are supplied explicitly by the contract/specification.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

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
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "QualityAttributeKind",
    "QualityAdjustmentFormulaKind",
    "QualityTierBand",
    "QualityAdjustmentRule",
    "QualityAdjustmentSpec",
    "build_quality_adjustment",
)


class QualityAttributeKind(StrEnum):
    """Supported physical commodity quality and eligibility attributes."""

    CRUDE_API_GRAVITY = "crude_api_gravity"
    CRUDE_SULPHUR = "crude_sulphur"
    GAS_CALORIFIC_VALUE = "gas_calorific_value"
    LNG_ENERGY_CONTENT = "lng_energy_content"
    COAL_ASH = "coal_ash"
    COAL_MOISTURE = "coal_moisture"
    COAL_SULPHUR = "coal_sulphur"
    COAL_HEAT_CONTENT = "coal_heat_content"
    GRAIN_PROTEIN = "grain_protein"
    GRAIN_MOISTURE = "grain_moisture"
    GRAIN_FOREIGN_MATERIAL = "grain_foreign_material"
    METAL_PURITY_ASSAY = "metal_purity_assay"
    CONCENTRATE_PAYABLE_METAL = "concentrate_payable_metal"
    PRECIOUS_METAL_FINENESS = "precious_metal_fineness"
    DAIRY_FAT_PROTEIN = "dairy_fat_protein"
    BIOFUEL_SUSTAINABILITY = "biofuel_sustainability"
    ENVIRONMENTAL_ELIGIBILITY = "environmental_eligibility"
    CUSTOM = "custom"


class QualityAdjustmentFormulaKind(StrEnum):
    """Contract-supplied mathematical formula for computing monetary quality adjustment."""

    LINEAR_PER_UNIT_STEP = "linear_per_unit_step"
    PROPORTIONAL_RATIO = "proportional_ratio"
    TIERED_SCHEDULE = "tiered_schedule"
    THRESHOLD_LUMP_OR_UNIT = "threshold_lump_or_unit"
    PAYABLE_CONTENT_ADJUSTMENT = "payable_content_adjustment"


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityTierBand:
    """Contractual tier band applying ``rate_per_unit`` to deviation within ``[lower_bound, upper_bound]``."""

    lower_bound: Decimal
    upper_bound: Decimal | None = None
    rate_per_unit: Decimal

    def __post_init__(self) -> None:
        lb = _exact_decimal(self.lower_bound, "lower_bound")
        object.__setattr__(self, "lower_bound", lb)
        if self.upper_bound is not None:
            ub = _exact_decimal(self.upper_bound, "upper_bound")
            if ub < lb:
                raise ValueError(f"upper_bound ({ub}) < lower_bound ({lb})")
            object.__setattr__(self, "upper_bound", ub)
        object.__setattr__(self, "rate_per_unit", _exact_decimal(self.rate_per_unit, "rate_per_unit"))


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityAdjustmentRule:
    """Single contract-supplied quality adjustment clause (bonus > 0, penalty < 0 in buyer-to-seller terms)."""

    rule_id: str
    attribute: QualityAttributeKind
    formula_kind: QualityAdjustmentFormulaKind
    reference_value: Decimal
    actual_value: Decimal
    step_size: Decimal = Decimal("1")
    bonus_rate_per_step: Decimal = Decimal("0")
    penalty_rate_per_step: Decimal = Decimal("0")
    higher_is_better: bool = True
    deadband_tolerance: Decimal = Decimal("0")
    base_unit_price: Decimal | None = None
    tiers: tuple[QualityTierBand, ...] = ()
    threshold_penalty_or_bonus_per_unit: Decimal = Decimal("0")
    payable_fraction_actual: Decimal | None = None
    payable_fraction_reference: Decimal | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        attr = (
            self.attribute
            if isinstance(self.attribute, QualityAttributeKind)
            else QualityAttributeKind(str(self.attribute))
        )
        fk = (
            self.formula_kind
            if isinstance(self.formula_kind, QualityAdjustmentFormulaKind)
            else QualityAdjustmentFormulaKind(str(self.formula_kind))
        )
        step = _exact_decimal(self.step_size, "step_size")
        if step <= Decimal("0"):
            raise ValueError(f"step_size must be > 0 (got {step})")
        db = _exact_decimal(self.deadband_tolerance, "deadband_tolerance")
        if db < Decimal("0"):
            raise ValueError(f"deadband_tolerance must be >= 0 (got {db})")

        object.__setattr__(self, "attribute", attr)
        object.__setattr__(self, "formula_kind", fk)
        object.__setattr__(self, "reference_value", _exact_decimal(self.reference_value, "reference_value"))
        object.__setattr__(self, "actual_value", _exact_decimal(self.actual_value, "actual_value"))
        object.__setattr__(self, "step_size", step)
        object.__setattr__(self, "bonus_rate_per_step", _exact_decimal(self.bonus_rate_per_step, "bonus_rate_per_step"))
        object.__setattr__(
            self, "penalty_rate_per_step", _exact_decimal(self.penalty_rate_per_step, "penalty_rate_per_step")
        )
        object.__setattr__(self, "deadband_tolerance", db)
        if self.base_unit_price is not None:
            object.__setattr__(self, "base_unit_price", _exact_decimal(self.base_unit_price, "base_unit_price"))
        object.__setattr__(self, "tiers", tuple(self.tiers))
        object.__setattr__(
            self,
            "threshold_penalty_or_bonus_per_unit",
            _exact_decimal(self.threshold_penalty_or_bonus_per_unit, "threshold_penalty_or_bonus_per_unit"),
        )
        if self.payable_fraction_actual is not None:
            object.__setattr__(
                self, "payable_fraction_actual", _exact_decimal(self.payable_fraction_actual, "payable_fraction_actual")
            )
        if self.payable_fraction_reference is not None:
            object.__setattr__(
                self,
                "payable_fraction_reference",
                _exact_decimal(self.payable_fraction_reference, "payable_fraction_reference"),
            )

    def evaluate_per_unit_adjustment(self) -> Decimal:
        """Compute signed per-unit price adjustment (+ = buyer pays seller bonus; - = seller credits buyer penalty)."""
        fk = self.formula_kind

        if fk is QualityAdjustmentFormulaKind.LINEAR_PER_UNIT_STEP:
            raw_diff = (self.actual_value - self.reference_value) if self.higher_is_better else (self.reference_value - self.actual_value)
            if abs(raw_diff) <= self.deadband_tolerance:
                return Decimal("0")
            effective = (raw_diff - self.deadband_tolerance) if raw_diff > Decimal("0") else (raw_diff + self.deadband_tolerance)
            steps = effective / self.step_size
            if steps > Decimal("0"):
                return steps * self.bonus_rate_per_step
            return steps * self.penalty_rate_per_step  # steps < 0 -> negative adjustment (credit to buyer)

        if fk is QualityAdjustmentFormulaKind.PROPORTIONAL_RATIO:
            if self.base_unit_price is None or self.reference_value == Decimal("0"):
                raise ValueError("PROPORTIONAL_RATIO requires base_unit_price and non-zero reference_value")
            # Multiply before dividing to avoid intermediate repeating-decimal truncation
            return (self.base_unit_price * (self.actual_value - self.reference_value)) / self.reference_value

        if fk is QualityAdjustmentFormulaKind.TIERED_SCHEDULE:
            for band in self.tiers:
                in_low = self.actual_value >= band.lower_bound
                in_high = band.upper_bound is None or self.actual_value <= band.upper_bound
                if in_low and in_high:
                    return band.rate_per_unit
            return Decimal("0")

        if fk is QualityAdjustmentFormulaKind.THRESHOLD_LUMP_OR_UNIT:
            breached = (
                self.actual_value < self.reference_value
                if self.higher_is_better
                else self.actual_value > self.reference_value
            )
            return self.threshold_penalty_or_bonus_per_unit if breached else Decimal("0")

        if fk is QualityAdjustmentFormulaKind.PAYABLE_CONTENT_ADJUSTMENT:
            if self.base_unit_price is None:
                raise ValueError("PAYABLE_CONTENT_ADJUSTMENT requires base_unit_price")
            p_act = self.payable_fraction_actual if self.payable_fraction_actual is not None else self.actual_value
            p_ref = self.payable_fraction_reference if self.payable_fraction_reference is not None else self.reference_value
            return self.base_unit_price * (p_act - p_ref)

        raise ValueError(f"Unsupported QualityAdjustmentFormulaKind: {fk!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityAdjustmentSpec:
    """Composite physical quality adjustment specification evaluating one or more contract rules."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    quantity: Decimal
    rules: Sequence[QualityAdjustmentRule]
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        rs = tuple(self.rules)
        if not rs:
            raise ValueError("QualityAdjustmentSpec requires at least one QualityAdjustmentRule")
        object.__setattr__(self, "rules", rs)


def build_quality_adjustment(
    spec: QualityAdjustmentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Evaluate all contract-supplied quality rules and return a decomposed :class:`CashFlow`."""
    if not isinstance(spec, QualityAdjustmentSpec):
        raise TypeError(f"Expected QualityAdjustmentSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.buyer

    total_signed = Decimal("0")
    components: list[CashFlowComponent] = []
    for rule in spec.rules:
        adj_per_unit = rule.evaluate_per_unit_adjustment()
        comp_signed = adj_per_unit * spec.quantity
        total_signed += comp_signed
        comp_obl = resolve_signed_obligation(
            comp_signed, str(ccy), nominal_payer=spec.buyer, nominal_receiver=spec.seller
        )
        components.append(
            CashFlowComponent(
                component_id=rule.rule_id,
                kind=CashFlowComponentKind.QUALITY_ADJUSTMENT,
                amount=comp_obl.magnitude,
                currency=ccy,
                direction=comp_obl.direction_for(persp),
                description=rule.description or rule.attribute.value,
                attributes={"quality_attribute": rule.attribute.value, "per_unit_adjustment": str(adj_per_unit)},
            )
        )

    if spec.precision_policy is not None:
        sign = Decimal("-1") if total_signed < Decimal("0") else Decimal("1")
        total_signed = sign * spec.precision_policy.apply(abs(total_signed))

    obl = resolve_signed_obligation(total_signed, str(ccy), nominal_payer=spec.buyer, nominal_receiver=spec.seller)
    cf_type = (
        CashFlowType.HEAT_CONTENT_ADJUSTMENT
        if len(spec.rules) == 1
        and spec.rules[0].attribute in (QualityAttributeKind.GAS_CALORIFIC_VALUE, QualityAttributeKind.COAL_HEAT_CONTENT, QualityAttributeKind.LNG_ENERGY_CONTENT)
        else CashFlowType.QUALITY_ADJUSTMENT
    )

    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="within_quality_deadband_or_exact_spec",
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
            formula="C_quality = Q * sum(rule_adjustment_per_unit)",
            known_inputs={"quantity": spec.quantity, "rule_count": len(spec.rules)},
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    return CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=cf_type,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        payer=obl.payer,
        receiver=obl.receiver,
        leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
        obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
        status=CashFlowStatus.CONFIRMED,
        state=state,
        components=tuple(components),
        metadata=spec.metadata,
    )

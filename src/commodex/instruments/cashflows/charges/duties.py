"""User-configurable import, export, and customs duties without hardcoded country tariff tables."""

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
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    NettingEligibility,
    SettlementMethod,
)
from ..identifiers import (
    AgreementId,
    CashFlowId,
    CommodityId,
    ContractId,
    CurrencyCode,
    InstrumentId,
    LegId,
    LocationId,
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import _enrich_metadata

__all__ = (
    "DutyKind",
    "DutyValuationBasis",
    "DutyRuleReference",
    "DutySpec",
    "DutyCalculationOutcome",
    "build_duty_cashflow",
)

_ZERO = Decimal("0")


class DutyKind(StrEnum):
    """Descriptive classification of import, export, or customs charges."""

    IMPORT_DUTY = "import_duty"
    EXPORT_DUTY = "export_duty"
    CUSTOMS_TARIFF = "customs_tariff"
    ANTI_DUMPING_DUTY = "anti_dumping_duty"
    COUNTERVAILING_DUTY = "countervailing_duty"
    CUSTOMS_LEVY = "customs_levy"
    EXCISE_CUSTOMS_CHARGE = "excise_customs_charge"


class DutyValuationBasis(StrEnum):
    """Mathematical method used to compute a user-configured customs duty."""

    AD_VALOREM = "ad_valorem"
    SPECIFIC_PER_UNIT = "specific_per_unit"
    COMPOUND = "compound"
    MIXED_HIGHER = "mixed_higher"
    MIXED_LOWER = "mixed_lower"
    EXEMPT = "exempt"


@dataclass(frozen=True, slots=True, kw_only=True)
class DutyRuleReference:
    """Provenance record for externally supplied customs tariff classification and validation."""

    rule_id: str
    tariff_code: str | None = None
    jurisdiction_label: str | None = None
    customs_authority_reference: str | None = None
    valuation_incoterm: str | None = None
    validated_externally: bool = False
    exemption_reference: str | None = None

    def __post_init__(self) -> None:
        if not self.rule_id or not self.rule_id.strip():
            raise ValueError("DutyRuleReference.rule_id must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class DutySpec:
    """User-configured import, export, or customs duty specification (no hardcoded statutory tariffs)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    customs_authority: PartyReference
    payment_date: date | None
    kind: DutyKind
    valuation_basis: DutyValuationBasis
    ad_valorem_rate: Decimal = _ZERO
    customs_value: Decimal | None = None
    specific_rate_per_unit: Decimal = _ZERO
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    minimum_duty: Decimal | None = None
    maximum_duty: Decimal | None = None
    rule_reference: DutyRuleReference | None = None
    determination_date: date | None = None
    location_id: LocationId | str | None = None
    trade_id: TradeId | str | None = None
    contract_id: ContractId | str | None = None
    agreement_id: AgreementId | str | None = None
    commodity_id: CommodityId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    settlement_method: SettlementMethod | None = None
    netting_eligibility: NettingEligibility = NettingEligibility.INELIGIBLE
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, DutyKind) else DutyKind(str(self.kind))
        vb = (
            self.valuation_basis
            if isinstance(self.valuation_basis, DutyValuationBasis)
            else DutyValuationBasis(str(self.valuation_basis))
        )
        avr = _exact_decimal(self.ad_valorem_rate, "DutySpec.ad_valorem_rate")
        sr = _exact_decimal(self.specific_rate_per_unit, "DutySpec.specific_rate_per_unit")
        if avr < _ZERO or sr < _ZERO:
            raise ValueError("Duty rates must be >= 0")

        cv: Decimal | None = None
        if self.customs_value is not None:
            cv = _exact_decimal(self.customs_value, "DutySpec.customs_value")
            if cv < _ZERO:
                raise ValueError("DutySpec.customs_value must be >= 0")

        qty: Decimal | None = None
        if self.quantity is not None:
            qty = _exact_decimal(self.quantity, "DutySpec.quantity")
            if qty < _ZERO:
                raise ValueError("DutySpec.quantity must be >= 0")

        min_d: Decimal | None = None
        max_d: Decimal | None = None
        if self.minimum_duty is not None:
            min_d = _exact_decimal(self.minimum_duty, "DutySpec.minimum_duty")
            if min_d < _ZERO:
                raise ValueError("DutySpec.minimum_duty must be >= 0")
        if self.maximum_duty is not None:
            max_d = _exact_decimal(self.maximum_duty, "DutySpec.maximum_duty")
            if max_d < _ZERO:
                raise ValueError("DutySpec.maximum_duty must be >= 0")
        if min_d is not None and max_d is not None and max_d < min_d:
            raise ValueError("DutySpec.maximum_duty cannot be less than minimum_duty")

        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "valuation_basis", vb)
        object.__setattr__(self, "ad_valorem_rate", avr)
        object.__setattr__(self, "specific_rate_per_unit", sr)
        object.__setattr__(self, "customs_value", cv)
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "minimum_duty", min_d)
        object.__setattr__(self, "maximum_duty", max_d)


@dataclass(frozen=True, slots=True, kw_only=True)
class DutyCalculationOutcome:
    """Result of evaluating a :class:`DutySpec` with ad valorem and specific breakdown."""

    resolved: bool
    ad_valorem_amount: Decimal | None
    specific_amount: Decimal | None
    total_duty: Decimal | None
    minimum_applied: bool = False
    maximum_applied: bool = False
    cashflow: CashFlow


def build_duty_cashflow(
    spec: DutySpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DutyCalculationOutcome:
    """Evaluate a user-configured :class:`DutySpec` and emit a `CashFlowType.DUTY` cashflow."""
    if not isinstance(spec, DutySpec):
        raise TypeError(f"Expected DutySpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.payer
    direction = direction_for_party(perspective, payer=spec.payer, receiver=spec.customs_authority)

    attrs = {
        **dict(spec.metadata.attributes),
        "duty_kind": spec.kind.value,
        "duty_valuation_basis": spec.valuation_basis.value,
    }
    if spec.quantity_unit is not None:
        attrs["quantity_unit"] = spec.quantity_unit
    if spec.rule_reference is not None:
        attrs["duty_rule_id"] = spec.rule_reference.rule_id
        attrs["duty_rule_validated_externally"] = spec.rule_reference.validated_externally
        if spec.rule_reference.tariff_code is not None:
            attrs["tariff_code"] = spec.rule_reference.tariff_code
        if spec.rule_reference.jurisdiction_label is not None:
            attrs["duty_jurisdiction_label"] = spec.rule_reference.jurisdiction_label
        if spec.rule_reference.valuation_incoterm is not None:
            attrs["valuation_incoterm"] = spec.rule_reference.valuation_incoterm
        if spec.rule_reference.exemption_reference is not None:
            attrs["duty_exemption_reference"] = spec.rule_reference.exemption_reference

    def _make_meta(extra: dict[str, object]) -> CashFlowMetadata:
        return _enrich_metadata(
            spec.metadata,
            attributes=extra,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            location_id=spec.location_id,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
        )

    if spec.valuation_basis is DutyValuationBasis.EXEMPT:
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.DUTY,
            economic_purpose=EconomicPurpose.TAX,
            amount=ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.payer,
            receiver=spec.customs_authority,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return DutyCalculationOutcome(
            resolved=True,
            ad_valorem_amount=_ZERO,
            specific_amount=_ZERO,
            total_duty=_ZERO,
            cashflow=cf,
        )

    needs_ad_valorem = spec.valuation_basis in {
        DutyValuationBasis.AD_VALOREM,
        DutyValuationBasis.COMPOUND,
        DutyValuationBasis.MIXED_HIGHER,
        DutyValuationBasis.MIXED_LOWER,
    }
    needs_specific = spec.valuation_basis in {
        DutyValuationBasis.SPECIFIC_PER_UNIT,
        DutyValuationBasis.COMPOUND,
        DutyValuationBasis.MIXED_HIGHER,
        DutyValuationBasis.MIXED_LOWER,
    }

    missing: list[str] = []
    if needs_ad_valorem and spec.customs_value is None:
        missing.append("customs_value")
    if needs_specific and spec.quantity is None:
        missing.append("quantity")

    if missing:
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=CashFlowType.DUTY,
            economic_purpose=EconomicPurpose.TAX,
            amount=UnresolvedAmount(
                currency=curr,
                outstanding_inputs=tuple(missing),
                unresolved_reason=f"Missing required customs duty inputs: {', '.join(missing)}",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            ),
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.payer,
            receiver=spec.customs_authority,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return DutyCalculationOutcome(
            resolved=False,
            ad_valorem_amount=None,
            specific_amount=None,
            total_duty=None,
            cashflow=cf,
        )

    av_amt = (spec.customs_value * spec.ad_valorem_rate) if (needs_ad_valorem and spec.customs_value is not None) else None
    sp_amt = (spec.quantity * spec.specific_rate_per_unit) if (needs_specific and spec.quantity is not None) else None

    components: list[CashFlowComponent] = []
    if spec.valuation_basis is DutyValuationBasis.AD_VALOREM:
        assert av_amt is not None
        raw = av_amt
        components.append(
            CashFlowComponent(
                component_id="duty-ad-valorem",
                kind=CashFlowComponentKind.DUTY,
                amount=av_amt,
                currency=curr,
                direction=direction,
                description="Ad valorem customs duty",
                taxable=False,
                attributes={"customs_value": str(spec.customs_value), "rate": str(spec.ad_valorem_rate)},
            )
        )
    elif spec.valuation_basis is DutyValuationBasis.SPECIFIC_PER_UNIT:
        assert sp_amt is not None
        raw = sp_amt
        components.append(
            CashFlowComponent(
                component_id="duty-specific",
                kind=CashFlowComponentKind.DUTY,
                amount=sp_amt,
                currency=curr,
                direction=direction,
                description="Specific per-unit customs duty",
                taxable=False,
                attributes={"quantity": str(spec.quantity), "rate": str(spec.specific_rate_per_unit)},
            )
        )
    elif spec.valuation_basis is DutyValuationBasis.COMPOUND:
        assert av_amt is not None and sp_amt is not None
        raw = av_amt + sp_amt
        components.append(
            CashFlowComponent(
                component_id="duty-ad-valorem",
                kind=CashFlowComponentKind.DUTY,
                amount=av_amt,
                currency=curr,
                direction=direction,
                description="Compound duty — ad valorem component",
                taxable=False,
                attributes={"customs_value": str(spec.customs_value), "rate": str(spec.ad_valorem_rate)},
            )
        )
        components.append(
            CashFlowComponent(
                component_id="duty-specific",
                kind=CashFlowComponentKind.DUTY,
                amount=sp_amt,
                currency=curr,
                direction=direction,
                description="Compound duty — specific per-unit component",
                taxable=False,
                attributes={"quantity": str(spec.quantity), "rate": str(spec.specific_rate_per_unit)},
            )
        )
    elif spec.valuation_basis is DutyValuationBasis.MIXED_HIGHER:
        assert av_amt is not None and sp_amt is not None
        raw = max(av_amt, sp_amt)
        components.append(
            CashFlowComponent(
                component_id="duty-mixed-higher",
                kind=CashFlowComponentKind.DUTY,
                amount=raw,
                currency=curr,
                direction=direction,
                description="Higher of ad valorem or specific customs duty",
                taxable=False,
            )
        )
    elif spec.valuation_basis is DutyValuationBasis.MIXED_LOWER:
        assert av_amt is not None and sp_amt is not None
        raw = min(av_amt, sp_amt)
        components.append(
            CashFlowComponent(
                component_id="duty-mixed-lower",
                kind=CashFlowComponentKind.DUTY,
                amount=raw,
                currency=curr,
                direction=direction,
                description="Lower of ad valorem or specific customs duty",
                taxable=False,
            )
        )
    else:  # pragma: no cover
        raise ValueError(f"Unsupported DutyValuationBasis: {spec.valuation_basis!r}")

    final = raw
    min_applied = False
    max_applied = False
    if spec.minimum_duty is not None and final < spec.minimum_duty:
        final = spec.minimum_duty
        min_applied = True
    if spec.maximum_duty is not None and final > spec.maximum_duty:
        final = spec.maximum_duty
        max_applied = True

    amount: AnyCashFlowAmount = (
        ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
        if final == _ZERO
        else KnownAmount(
            value=final,
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    )

    attrs["minimum_applied"] = min_applied
    attrs["maximum_applied"] = max_applied
    cf = CashFlow(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=CashFlowType.DUTY,
        economic_purpose=EconomicPurpose.TAX,
        amount=amount,
        currency=curr,
        direction=direction,
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        status=CashFlowStatus.CONFIRMED,
        payer=spec.payer,
        receiver=spec.customs_authority,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=tuple(components),
        metadata=_make_meta(attrs),
    )
    return DutyCalculationOutcome(
        resolved=True,
        ad_valorem_amount=av_amt,
        specific_amount=sp_amt,
        total_duty=final,
        minimum_applied=min_applied,
        maximum_applied=max_applied,
        cashflow=cf,
    )

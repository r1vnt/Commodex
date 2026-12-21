"""User-configurable tax and levy cashflows without hardcoded jurisdiction-specific tax rules."""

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
    ObligationId,
    TradeId,
)
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .fees import ChargeCalculationBasis, _enrich_metadata

__all__ = (
    "TaxKind",
    "TaxInclusionMode",
    "TaxRuleReference",
    "TaxSpec",
    "TaxCalculationOutcome",
    "build_tax_cashflow",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class TaxKind(StrEnum):
    """Descriptive classification of a user-configured tax or statutory levy."""

    VAT = "vat"
    GST = "gst"
    SALES_TAX = "sales_tax"
    EXCISE = "excise"
    CARBON_TAX = "carbon_tax"
    SEVERANCE_TAX = "severance_tax"
    WITHHOLDING_TAX = "withholding_tax"
    STAMP_DUTY = "stamp_duty"
    ENVIRONMENTAL_LEVY = "environmental_levy"
    CUSTOM_TAX = "custom_tax"


class TaxInclusionMode(StrEnum):
    """How a user-supplied tax rate applies to the supplied taxable base."""

    EXCLUSIVE = "exclusive"
    INCLUSIVE = "inclusive"
    SPECIFIC_PER_UNIT = "specific_per_unit"
    EXEMPT_ZERO_RATED = "exempt_zero_rated"


@dataclass(frozen=True, slots=True, kw_only=True)
class TaxRuleReference:
    """Provenance record for an externally validated, user-supplied tax configuration."""

    rule_id: str
    jurisdiction_label: str | None = None
    authority_reference: str | None = None
    validated_externally: bool = False
    exemption_reference: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        if not self.rule_id or not self.rule_id.strip():
            raise ValueError("TaxRuleReference.rule_id must be non-empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class TaxSpec:
    """User-configured tax calculation specification (no hardcoded jurisdiction rates)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    kind: TaxKind
    taxable_basis: ChargeCalculationBasis
    inclusion_mode: TaxInclusionMode = TaxInclusionMode.EXCLUSIVE
    tax_rate: Decimal = _ZERO
    taxable_base_value: Decimal | None = None
    prior_tax_amount: Decimal = _ZERO
    include_prior_tax_in_base: bool = False
    minimum_tax: Decimal | None = None
    maximum_tax: Decimal | None = None
    basis_unit: str | None = None
    rule_reference: TaxRuleReference | None = None
    determination_date: date | None = None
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
        k = self.kind if isinstance(self.kind, TaxKind) else TaxKind(str(self.kind))
        tb = (
            self.taxable_basis
            if isinstance(self.taxable_basis, ChargeCalculationBasis)
            else ChargeCalculationBasis(str(self.taxable_basis))
        )
        im = (
            self.inclusion_mode
            if isinstance(self.inclusion_mode, TaxInclusionMode)
            else TaxInclusionMode(str(self.inclusion_mode))
        )
        rt = _exact_decimal(self.tax_rate, "TaxSpec.tax_rate")
        if rt < _ZERO:
            raise ValueError(f"TaxSpec.tax_rate must be >= 0, got {rt}")
        if im is TaxInclusionMode.EXEMPT_ZERO_RATED and rt != _ZERO:
            raise ValueError("EXEMPT_ZERO_RATED tax must have tax_rate == 0")
        pt = _exact_decimal(self.prior_tax_amount, "TaxSpec.prior_tax_amount")
        if pt < _ZERO:
            raise ValueError("TaxSpec.prior_tax_amount must be >= 0")

        tbv: Decimal | None = None
        if self.taxable_base_value is not None:
            tbv = _exact_decimal(self.taxable_base_value, "TaxSpec.taxable_base_value")
            if tbv < _ZERO:
                raise ValueError(f"TaxSpec.taxable_base_value must be >= 0, got {tbv}")

        min_t: Decimal | None = None
        max_t: Decimal | None = None
        if self.minimum_tax is not None:
            min_t = _exact_decimal(self.minimum_tax, "TaxSpec.minimum_tax")
            if min_t < _ZERO:
                raise ValueError("TaxSpec.minimum_tax must be >= 0")
        if self.maximum_tax is not None:
            max_t = _exact_decimal(self.maximum_tax, "TaxSpec.maximum_tax")
            if max_t < _ZERO:
                raise ValueError("TaxSpec.maximum_tax must be >= 0")
        if min_t is not None and max_t is not None and max_t < min_t:
            raise ValueError("TaxSpec.maximum_tax cannot be less than minimum_tax")

        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "taxable_basis", tb)
        object.__setattr__(self, "inclusion_mode", im)
        object.__setattr__(self, "tax_rate", rt)
        object.__setattr__(self, "taxable_base_value", tbv)
        object.__setattr__(self, "prior_tax_amount", pt)
        object.__setattr__(self, "minimum_tax", min_t)
        object.__setattr__(self, "maximum_tax", max_t)


@dataclass(frozen=True, slots=True, kw_only=True)
class TaxCalculationOutcome:
    """Result of evaluating a user-configured :class:`TaxSpec`."""

    resolved: bool
    effective_taxable_base: Decimal | None
    net_amount_excluding_tax: Decimal | None
    tax_amount: Decimal | None
    gross_amount_including_tax: Decimal | None
    minimum_applied: bool = False
    maximum_applied: bool = False
    cashflow: CashFlow


def _cashflow_type_for_tax(kind: TaxKind) -> CashFlowType:
    if kind is TaxKind.WITHHOLDING_TAX:
        return CashFlowType.WITHHOLDING
    if kind is TaxKind.ENVIRONMENTAL_LEVY:
        return CashFlowType.LEVY
    return CashFlowType.TAX


def build_tax_cashflow(
    spec: TaxSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> TaxCalculationOutcome:
    """Evaluate a user-supplied :class:`TaxSpec` and emit a `CashFlow` with `EconomicPurpose.TAX`."""
    if not isinstance(spec, TaxSpec):
        raise TypeError(f"Expected TaxSpec, got {type(spec).__name__}")

    curr = spec.currency if isinstance(spec.currency, CurrencyCode) else CurrencyCode(spec.currency)
    perspective = perspective_party if perspective_party is not None else spec.payer
    direction = direction_for_party(perspective, payer=spec.payer, receiver=spec.receiver)
    cf_type = _cashflow_type_for_tax(spec.kind)

    attrs = {
        **dict(spec.metadata.attributes),
        "tax_kind": spec.kind.value,
        "taxable_basis": spec.taxable_basis.value,
        "tax_inclusion_mode": spec.inclusion_mode.value,
        "tax_rate": str(spec.tax_rate),
    }
    if spec.basis_unit is not None:
        attrs["basis_unit"] = spec.basis_unit
    if spec.rule_reference is not None:
        attrs["tax_rule_id"] = spec.rule_reference.rule_id
        attrs["tax_rule_validated_externally"] = spec.rule_reference.validated_externally
        if spec.rule_reference.jurisdiction_label is not None:
            attrs["tax_jurisdiction_label"] = spec.rule_reference.jurisdiction_label
        if spec.rule_reference.authority_reference is not None:
            attrs["tax_authority_reference"] = spec.rule_reference.authority_reference
        if spec.rule_reference.exemption_reference is not None:
            attrs["tax_exemption_reference"] = spec.rule_reference.exemption_reference

    def _make_meta(extra: dict[str, object]) -> CashFlowMetadata:
        return _enrich_metadata(
            spec.metadata,
            attributes=extra,
            settlement_method=spec.settlement_method,
            netting_eligibility=spec.netting_eligibility,
            trade_id=spec.trade_id,
            contract_id=spec.contract_id,
            agreement_id=spec.agreement_id,
            commodity_id=spec.commodity_id,
        )

    if spec.inclusion_mode is TaxInclusionMode.EXEMPT_ZERO_RATED:
        effective_base = spec.taxable_base_value
        amount: AnyCashFlowAmount = ZeroAmount(
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.TAX,
            amount=amount,
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.CONFIRMED,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return TaxCalculationOutcome(
            resolved=True,
            effective_taxable_base=effective_base,
            net_amount_excluding_tax=effective_base,
            tax_amount=_ZERO,
            gross_amount_including_tax=effective_base,
            cashflow=cf,
        )

    if spec.taxable_base_value is None:
        unresolved = UnresolvedAmount(
            currency=curr,
            outstanding_inputs=(spec.taxable_basis.value,),
            unresolved_reason=f"Missing required taxable base value for {spec.taxable_basis.value}",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        cf = CashFlow(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.TAX,
            amount=unresolved,
            currency=curr,
            direction=direction,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            status=CashFlowStatus.UNRESOLVED,
            payer=spec.payer,
            receiver=spec.receiver,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            metadata=_make_meta(attrs),
        )
        return TaxCalculationOutcome(
            resolved=False,
            effective_taxable_base=None,
            net_amount_excluding_tax=None,
            tax_amount=None,
            gross_amount_including_tax=None,
            cashflow=cf,
        )

    effective_base = spec.taxable_base_value + (
        spec.prior_tax_amount if spec.include_prior_tax_in_base else _ZERO
    )

    if spec.inclusion_mode is TaxInclusionMode.EXCLUSIVE:
        raw_tax = effective_base * spec.tax_rate
        net_excl: Decimal | None = effective_base
    elif spec.inclusion_mode is TaxInclusionMode.INCLUSIVE:
        raw_tax = (effective_base * spec.tax_rate) / (_ONE + spec.tax_rate)
        net_excl = effective_base - raw_tax
    elif spec.inclusion_mode is TaxInclusionMode.SPECIFIC_PER_UNIT:
        raw_tax = effective_base * spec.tax_rate
        net_excl = None
    else:  # pragma: no cover
        raise ValueError(f"Unsupported TaxInclusionMode: {spec.inclusion_mode!r}")

    final_tax = raw_tax
    min_applied = False
    max_applied = False
    if spec.minimum_tax is not None and final_tax < spec.minimum_tax:
        final_tax = spec.minimum_tax
        min_applied = True
    if spec.maximum_tax is not None and final_tax > spec.maximum_tax:
        final_tax = spec.maximum_tax
        max_applied = True

    gross_incl: Decimal | None
    if spec.inclusion_mode is TaxInclusionMode.INCLUSIVE:
        gross_incl = effective_base
        net_excl = effective_base - final_tax
    elif net_excl is not None:
        gross_incl = net_excl + final_tax
    else:
        gross_incl = None

    amount = (
        ZeroAmount(currency=curr, precision_policy=spec.precision_policy, provenance=spec.provenance)
        if final_tax == _ZERO
        else KnownAmount(
            value=final_tax,
            currency=curr,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
    )

    components = (
        CashFlowComponent(
            component_id="tax-base",
            kind=CashFlowComponentKind.TAX,
            amount=final_tax,
            currency=curr,
            direction=direction,
            description=f"{spec.kind.value} ({spec.inclusion_mode.value})",
            taxable=False,
            attributes={"taxable_base": str(effective_base), "rate": str(spec.tax_rate)},
        ),
    )

    attrs["effective_taxable_base"] = str(effective_base)
    attrs["minimum_applied"] = min_applied
    attrs["maximum_applied"] = max_applied
    cf = CashFlow(
        cashflow_id=spec.cashflow_id,
        instrument_id=spec.instrument_id,
        cashflow_type=cf_type,
        economic_purpose=EconomicPurpose.TAX,
        amount=amount,
        currency=curr,
        direction=direction,
        payment_date=spec.payment_date,
        determination_date=spec.determination_date,
        status=CashFlowStatus.CONFIRMED,
        payer=spec.payer,
        receiver=spec.receiver,
        leg_id=spec.leg_id,
        obligation_id=spec.obligation_id,
        components=components,
        metadata=_make_meta(attrs),
    )
    return TaxCalculationOutcome(
        resolved=True,
        effective_taxable_base=effective_base,
        net_amount_excluding_tax=net_excl,
        tax_amount=final_tax,
        gross_amount_including_tax=gross_incl,
        minimum_applied=min_applied,
        maximum_applied=max_applied,
        cashflow=cf,
    )

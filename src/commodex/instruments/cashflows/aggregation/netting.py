"""Contractual payment netting strictly separated from calculational aggregation, preserving all gross cashflows."""

from __future__ import annotations

from .. import exceptions as errors

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ....core.units.currencies import FXFixing, FXRateSet
from ...specifications.identifiers import _text
from ..base import CashFlow
from ..currency.fx import (
    ContractualFixedFXRate,
    FXConversionResult,
    FXFixingRequirement,
    resolve_fx_conversion,
)
from ..currency.roles import CurrencyRole
from ..currency.rounding import RoundingSchedule
from ..direction import resolve_signed_obligation
from ..enums import (
    CashFlowCategory,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    NettingEligibility,
    SettlementMethod,
)
from ..identifiers import AgreementId, CashFlowId, ClearingHouseId, CurrencyCode, InstrumentId
from ..money import Money
from ..projection.models import is_determined_obligation
from ..references import PartyReference
from .enums import NettingRejectionReason, NettingType

__all__ = (
    "CrossCurrencyNettingRule",
    "NettingAgreementRule",
    "NettingExclusion",
    "NetPaymentInstruction",
    "NettingResult",
    "execute_netting",
    "net_instrument_legs",
)

_ZERO = Decimal("0")
_INACTIVE_STATUSES = frozenset({CashFlowStatus.CANCELLED, CashFlowStatus.SUPERSEDED, CashFlowStatus.REVERSED})


def _legal_entity_key(party: PartyReference) -> str:
    return party.legal_entity_identifier or party.party_id


@dataclass(frozen=True, slots=True, kw_only=True)
class CrossCurrencyNettingRule:
    """Explicit contractual FX conversion rule required for cross-currency payment netting."""

    target_currency: CurrencyCode
    conversion_date: date
    fx_fixings_by_source_currency: Mapping[CurrencyCode, FXFixing] = field(
        default_factory=lambda: MappingProxyType({})
    )
    fx_rate_set: FXRateSet | None = None
    fixed_rates_by_source_currency: Mapping[CurrencyCode, ContractualFixedFXRate] = field(
        default_factory=lambda: MappingProxyType({})
    )
    required_source: str | None = None
    triangulation_pivot: CurrencyCode | None = None
    rounding_schedule: RoundingSchedule | None = None

    def __post_init__(self) -> None:
        tc = (
            self.target_currency
            if isinstance(self.target_currency, CurrencyCode)
            else CurrencyCode(str(self.target_currency))
        )
        if type(self.conversion_date) is not date:
            raise TypeError("conversion_date must be a datetime.date")
        fix_map = MappingProxyType(
            {
                (k if isinstance(k, CurrencyCode) else CurrencyCode(str(k))): v
                for k, v in self.fx_fixings_by_source_currency.items()
            }
        )
        fixed_map = MappingProxyType(
            {
                (k if isinstance(k, CurrencyCode) else CurrencyCode(str(k))): v
                for k, v in self.fixed_rates_by_source_currency.items()
            }
        )
        object.__setattr__(self, "target_currency", tc)
        object.__setattr__(self, "fx_fixings_by_source_currency", fix_map)
        object.__setattr__(self, "fixed_rates_by_source_currency", fixed_map)
        if self.triangulation_pivot is not None and not isinstance(self.triangulation_pivot, CurrencyCode):
            object.__setattr__(self, "triangulation_pivot", CurrencyCode(str(self.triangulation_pivot)))


@dataclass(frozen=True, kw_only=True)
class NettingAgreementRule:
    """Explicit contractual or clearing netting agreement establishing an enforceable right to net.

    Same counterparty alone NEVER establishes a contractual right to net; an explicit enforceable
    agreement rule is required for bilateral, multi-transaction, clearing, cross-currency, and closeout netting.
    """

    agreement_id: AgreementId
    netting_type: NettingType
    enforceable: bool = True
    party_a: PartyReference | None = None
    party_b: PartyReference | None = None
    clearing_house_id: ClearingHouseId | None = None
    allowed_currencies: frozenset[CurrencyCode] = frozenset()
    allowed_settlement_methods: frozenset[SettlementMethod] = frozenset()
    excluded_cashflow_types: frozenset[CashFlowType] = frozenset()
    excluded_categories: frozenset[CashFlowCategory] = frozenset()
    excluded_economic_purposes: frozenset[EconomicPurpose] = frozenset()
    require_determined_only: bool = True
    require_matching_agreement_reference: bool = True
    closeout_date: date | None = None
    cross_currency_rule: CrossCurrencyNettingRule | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        aid = (
            self.agreement_id
            if isinstance(self.agreement_id, AgreementId)
            else AgreementId(str(self.agreement_id))
        )
        nt = self.netting_type if isinstance(self.netting_type, NettingType) else NettingType(str(self.netting_type))
        object.__setattr__(self, "agreement_id", aid)
        object.__setattr__(self, "netting_type", nt)
        if self.clearing_house_id is not None and not isinstance(self.clearing_house_id, ClearingHouseId):
            object.__setattr__(self, "clearing_house_id", ClearingHouseId(str(self.clearing_house_id)))
        object.__setattr__(
            self,
            "allowed_currencies",
            frozenset(c if isinstance(c, CurrencyCode) else CurrencyCode(str(c)) for c in self.allowed_currencies),
        )
        object.__setattr__(
            self,
            "allowed_settlement_methods",
            frozenset(
                m if isinstance(m, SettlementMethod) else SettlementMethod(str(m))
                for m in self.allowed_settlement_methods
            ),
        )
        object.__setattr__(
            self,
            "excluded_cashflow_types",
            frozenset(
                t if isinstance(t, CashFlowType) else CashFlowType(str(t)) for t in self.excluded_cashflow_types
            ),
        )
        object.__setattr__(
            self,
            "excluded_categories",
            frozenset(
                c if isinstance(c, CashFlowCategory) else CashFlowCategory(str(c)) for c in self.excluded_categories
            ),
        )
        object.__setattr__(
            self,
            "excluded_economic_purposes",
            frozenset(
                p if isinstance(p, EconomicPurpose) else EconomicPurpose(str(p))
                for p in self.excluded_economic_purposes
            ),
        )
        if self.closeout_date is not None and type(self.closeout_date) is not date:
            raise TypeError("closeout_date must be a datetime.date or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class NettingExclusion:
    """Explicit record explaining why a cashflow was excluded from contractual netting."""

    cashflow_id: CashFlowId
    reasons: tuple[NettingRejectionReason, ...]
    detail: str


@dataclass(frozen=True, kw_only=True)
class NetPaymentInstruction:
    """Netted settlement instruction preserving every underlying original gross :class:`CashFlow`."""

    net_instruction_id: str
    netting_type: NettingType
    currency: CurrencyCode
    payment_date: date | None
    payer: PartyReference | None
    receiver: PartyReference | None
    net_amount: Decimal
    perspective_party: PartyReference | None
    direction: CashFlowDirection
    gross_inflows: Decimal
    gross_outflows: Decimal
    gross_cashflows: tuple[CashFlow, ...]
    agreement_id: AgreementId | None = None
    instrument_id: InstrumentId | None = None
    clearing_house_id: ClearingHouseId | None = None
    settlement_method: SettlementMethod | None = None
    fx_conversions: tuple[FXConversionResult, ...] = ()
    modifies_payment_obligation: bool = True

    @property
    def gross_cashflow_ids(self) -> tuple[CashFlowId, ...]:
        return tuple(cf.cashflow_id for cf in self.gross_cashflows)

    @property
    def is_extinguished_by_zero_net(self) -> bool:
        return self.net_amount == _ZERO

    @property
    def signed_net_amount(self) -> Decimal:
        return self.net_amount * self.direction.sign

    @property
    def net_money(self) -> Money:
        return Money(self.signed_net_amount, self.currency)


@dataclass(frozen=True, kw_only=True)
class NettingResult:
    """Complete result of calculational or contractual netting, preserving gross flows and exclusions."""

    netting_type: NettingType
    agreement_id: AgreementId | None
    modifies_payment_obligation: bool
    net_instructions: tuple[NetPaymentInstruction, ...] = ()
    preserved_gross_cashflows: tuple[CashFlow, ...] = ()
    exclusions: tuple[NettingExclusion, ...] = ()


def _validate_eligibility(
    cf: CashFlow,
    netting_type: NettingType,
    rule: NettingAgreementRule | None,
) -> list[NettingRejectionReason]:
    reasons: list[NettingRejectionReason] = []
    meta = cf.metadata

    if cf.status in _INACTIVE_STATUSES:
        reasons.append(NettingRejectionReason.INACTIVE_STATUS)

    if netting_type is NettingType.SAME_CURRENCY_ARITHMETIC:
        if not cf.amount.has_value or cf.amount.value is None:
            reasons.append(NettingRejectionReason.NOT_DETERMINED)
        return reasons

    # Contractual payment netting requires enforceable agreement (except optional for single INSTRUMENT_LEG)
    if netting_type is not NettingType.INSTRUMENT_LEG:
        if rule is None:
            reasons.append(NettingRejectionReason.MISSING_AGREEMENT)
            return reasons
        if not rule.enforceable:
            reasons.append(NettingRejectionReason.UNENFORCEABLE_AGREEMENT)

    if rule is not None and not rule.enforceable:
        reasons.append(NettingRejectionReason.UNENFORCEABLE_AGREEMENT)

    # Determined-only check
    require_det = rule.require_determined_only if rule is not None else True
    if require_det and not is_determined_obligation(cf):
        reasons.append(NettingRejectionReason.NOT_DETERMINED)
    elif not cf.amount.has_value or cf.amount.value is None:
        reasons.append(NettingRejectionReason.NOT_DETERMINED)

    # Netting eligibility checks
    elig = meta.netting_eligibility
    if elig is NettingEligibility.INELIGIBLE:
        reasons.append(NettingRejectionReason.NETTING_ELIGIBILITY_DENIED)
    elif netting_type is NettingType.CLOSEOUT:
        if elig not in {NettingEligibility.ELIGIBLE, NettingEligibility.CLOSEOUT_ONLY}:
            reasons.append(NettingRejectionReason.NETTING_ELIGIBILITY_DENIED)
    elif netting_type is NettingType.CLEARING:
        if elig not in {
            NettingEligibility.ELIGIBLE,
            NettingEligibility.PAYMENT_ONLY,
            NettingEligibility.MULTILATERAL_ONLY,
        }:
            reasons.append(NettingRejectionReason.NETTING_ELIGIBILITY_DENIED)
    else:
        if elig not in {
            NettingEligibility.ELIGIBLE,
            NettingEligibility.PAYMENT_ONLY,
            NettingEligibility.BILATERAL_ONLY,
        }:
            reasons.append(NettingRejectionReason.NETTING_ELIGIBILITY_DENIED)

    # Payment date check (closeout allows differing original payment dates)
    if netting_type is not NettingType.CLOSEOUT and cf.effective_payment_date is None:
        reasons.append(NettingRejectionReason.PAYMENT_DATE_MISSING)

    # Agreement membership check
    if rule is not None and rule.require_matching_agreement_reference and netting_type not in {
        NettingType.INSTRUMENT_LEG,
        NettingType.CLEARING,
    }:
        cf_agr = meta.agreement_reference.agreement_id if meta.agreement_reference is not None else None
        if cf_agr != rule.agreement_id:
            reasons.append(NettingRejectionReason.AGREEMENT_MISMATCH)

    # Clearing house membership check
    if netting_type is NettingType.CLEARING and rule is not None:
        if rule.clearing_house_id is not None and meta.clearing_house_id != rule.clearing_house_id:
            reasons.append(NettingRejectionReason.CLEARING_HOUSE_MISMATCH)
        if meta.settlement_method is not None and meta.settlement_method is not SettlementMethod.CLEARING_HOUSE:
            reasons.append(NettingRejectionReason.SETTLEMENT_METHOD_INCOMPATIBLE)

    # Legal entity compatibility check
    if rule is not None and rule.party_a is not None and rule.party_b is not None:
        if cf.payer is None or cf.receiver is None:
            reasons.append(NettingRejectionReason.LEGAL_ENTITY_INCOMPATIBLE)
        else:
            allowed_pair = {_legal_entity_key(rule.party_a), _legal_entity_key(rule.party_b)}
            cf_pair = {_legal_entity_key(cf.payer), _legal_entity_key(cf.receiver)}
            if cf_pair != allowed_pair:
                reasons.append(NettingRejectionReason.LEGAL_ENTITY_INCOMPATIBLE)

    # Settlement mechanism compatibility
    if rule is not None and rule.allowed_settlement_methods:
        if meta.settlement_method is None or meta.settlement_method not in rule.allowed_settlement_methods:
            reasons.append(NettingRejectionReason.SETTLEMENT_METHOD_INCOMPATIBLE)

    # Currency compatibility
    if rule is not None and rule.allowed_currencies and cf.currency not in rule.allowed_currencies:
        reasons.append(NettingRejectionReason.CURRENCY_INCOMPATIBLE)

    # Contractual restrictions
    if rule is not None:
        if isinstance(cf.cashflow_type, CashFlowType) and cf.cashflow_type in rule.excluded_cashflow_types:
            reasons.append(NettingRejectionReason.CONTRACTUAL_RESTRICTION)
        if cf.category in rule.excluded_categories:
            reasons.append(NettingRejectionReason.CONTRACTUAL_RESTRICTION)
        if cf.economic_purpose in rule.excluded_economic_purposes:
            reasons.append(NettingRejectionReason.CONTRACTUAL_RESTRICTION)

    # Cross-currency rule check
    if netting_type is NettingType.CROSS_CURRENCY:
        if rule is None or rule.cross_currency_rule is None:
            reasons.append(NettingRejectionReason.MISSING_FX_CONVERSION_RULE)

    return reasons


def execute_netting(
    cashflows: Sequence[CashFlow],
    *,
    netting_type: NettingType | str,
    agreement_rule: NettingAgreementRule | None = None,
    perspective_party: PartyReference | None = None,
    instruction_id_prefix: str = "NET",
) -> NettingResult:
    """Perform calculational arithmetic netting or validated contractual payment netting.

    - Preserves all original gross :class:`CashFlow` objects untouched on every :class:`NetPaymentInstruction`
      and on :attr:`NettingResult.preserved_gross_cashflows`.
    - Rejects contractual netting when no explicit enforceable :class:`NettingAgreementRule` exists
      (same counterparty alone is never treated as a right to net).
    - Validates legal entity, currency, payment date, agreement membership, settlement mechanism,
      netting eligibility, and contractual restrictions.
    """
    nt = netting_type if isinstance(netting_type, NettingType) else NettingType(str(netting_type))
    if agreement_rule is not None and not isinstance(agreement_rule, NettingAgreementRule):
        raise TypeError(f"Expected NettingAgreementRule, got {type(agreement_rule).__name__}")
    if nt is NettingType.CROSS_CURRENCY and (agreement_rule is None or agreement_rule.cross_currency_rule is None):
        raise errors.IncompatibleNettingError("CROSS_CURRENCY netting requires an explicit NettingAgreementRule with cross_currency_rule")

    prefix = _text(instruction_id_prefix, "instruction_id_prefix")
    eligible_cfs: list[CashFlow] = []
    exclusions: list[NettingExclusion] = []

    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        reasons = _validate_eligibility(cf, nt, agreement_rule)
        if reasons:
            exclusions.append(
                NettingExclusion(
                    cashflow_id=cf.cashflow_id,
                    reasons=tuple(dict.fromkeys(reasons)),
                    detail="; ".join(r.value for r in dict.fromkeys(reasons)),
                )
            )
        else:
            eligible_cfs.append(cf)

    # Group eligible cashflows into compatible netting sets
    # Each netting set guarantees identical legal entities, settlement method, currency (unless cross-ccy), and payment date (unless closeout)
    sets: dict[tuple[object, ...], list[CashFlow]] = {}
    for cf in eligible_cfs:
        if cf.payer is not None and cf.receiver is not None:
            le_pair = tuple(sorted((_legal_entity_key(cf.payer), _legal_entity_key(cf.receiver))))
        else:
            le_pair = ("unknown", "unknown")

        pay_date = (
            (agreement_rule.closeout_date if agreement_rule and agreement_rule.closeout_date else None)
            if nt is NettingType.CLOSEOUT
            else cf.effective_payment_date
        )
        ccy_key = (
            str(agreement_rule.cross_currency_rule.target_currency)
            if (nt is NettingType.CROSS_CURRENCY and agreement_rule and agreement_rule.cross_currency_rule)
            else str(cf.currency)
        )
        sm_key = cf.metadata.settlement_method.value if cf.metadata.settlement_method is not None else "unspecified"

        if nt is NettingType.SAME_CURRENCY_ARITHMETIC:
            group_key: tuple[object, ...] = (ccy_key, pay_date)
        elif nt is NettingType.INSTRUMENT_LEG:
            group_key = (str(cf.instrument_id), le_pair, ccy_key, pay_date, sm_key)
        elif nt is NettingType.CLEARING:
            ch_id = str(cf.metadata.clearing_house_id) if cf.metadata.clearing_house_id else "unknown_ccp"
            group_key = (ch_id, ccy_key, pay_date, sm_key)
        else:
            agr_id = str(agreement_rule.agreement_id) if agreement_rule is not None else "none"
            group_key = (agr_id, le_pair, ccy_key, pay_date, sm_key)

        sets.setdefault(group_key, []).append(cf)

    instructions: list[NetPaymentInstruction] = []
    preserved_gross: list[CashFlow] = []
    seq = 0

    for gkey in sorted(sets.keys(), key=lambda k: tuple(str(x) for x in k)):
        group = sets[gkey]
        seq += 1
        inst_id = f"{prefix}-{seq:04d}"

        # Identify the two counterparties & reporting perspective for exact signing
        first = group[0]
        anchor_party = perspective_party
        if anchor_party is None:
            if agreement_rule is not None and agreement_rule.party_a is not None:
                anchor_party = agreement_rule.party_a
            else:
                anchor_party = first.receiver or first.payer

        other_party: PartyReference | None = None
        if anchor_party is not None:
            for cf in group:
                if cf.payer is not None and _legal_entity_key(cf.payer) != _legal_entity_key(anchor_party):
                    other_party = cf.payer
                    break
                if cf.receiver is not None and _legal_entity_key(cf.receiver) != _legal_entity_key(anchor_party):
                    other_party = cf.receiver
                    break

        target_ccy = (
            agreement_rule.cross_currency_rule.target_currency
            if (nt is NettingType.CROSS_CURRENCY and agreement_rule and agreement_rule.cross_currency_rule)
            else first.currency
        )
        pay_date = (
            (agreement_rule.closeout_date if agreement_rule and agreement_rule.closeout_date else None)
            if nt is NettingType.CLOSEOUT
            else first.effective_payment_date
        )

        gross_in = _ZERO
        gross_out = _ZERO
        fx_audits: list[FXConversionResult] = []
        included_in_set: list[CashFlow] = []

        for cf in group:
            assert cf.amount.value is not None
            if anchor_party is not None and cf.payer is not None and cf.receiver is not None:
                if _legal_entity_key(cf.receiver) == _legal_entity_key(anchor_party):
                    signed_raw = cf.amount.value
                elif _legal_entity_key(cf.payer) == _legal_entity_key(anchor_party):
                    signed_raw = -cf.amount.value
                else:
                    signed_raw = cf.signed_amount or _ZERO
            else:
                signed_raw = cf.signed_amount or _ZERO

            if nt is NettingType.CROSS_CURRENCY and cf.currency != target_ccy:
                assert agreement_rule is not None and agreement_rule.cross_currency_rule is not None
                cc_rule = agreement_rule.cross_currency_rule
                req = FXFixingRequirement(
                    source_currency=str(cf.currency),
                    target_currency=target_ccy,
                    conversion_date=cc_rule.conversion_date,
                    source_role=CurrencyRole.CONTRACT,
                    target_role=CurrencyRole.SETTLEMENT,
                    required_source=cc_rule.required_source,
                    triangulation_pivot=cc_rule.triangulation_pivot,
                    allow_triangulation=cc_rule.fx_rate_set is not None,
                )
                conv = resolve_fx_conversion(
                    Money(abs(signed_raw), cf.currency),
                    req,
                    fx_fixing=cc_rule.fx_fixings_by_source_currency.get(cf.currency),
                    fx_rate_set=cc_rule.fx_rate_set if cf.currency not in cc_rule.fx_fixings_by_source_currency else None,
                    fixed_rate=cc_rule.fixed_rates_by_source_currency.get(cf.currency),
                    rounding_schedule=cc_rule.rounding_schedule,
                )
                if not conv.resolved or conv.rounded_converted_amount is None:
                    exclusions.append(
                        NettingExclusion(
                            cashflow_id=cf.cashflow_id,
                            reasons=(NettingRejectionReason.MISSING_FX_CONVERSION_RULE,),
                            detail=conv.unresolved_reason or "Missing FX fixing for cross-currency netting",
                        )
                    )
                    continue
                fx_audits.append(conv)
                signed_val = conv.rounded_converted_amount if signed_raw >= _ZERO else -conv.rounded_converted_amount
            else:
                signed_val = signed_raw

            included_in_set.append(cf)
            if signed_val > _ZERO:
                gross_in += signed_val
            elif signed_val < _ZERO:
                gross_out += abs(signed_val)

        if not included_in_set:
            continue

        signed_net = gross_in - gross_out
        if anchor_party is not None and other_party is not None:
            # signed_net > 0 means anchor_party RECEIVES from other_party
            obl = resolve_signed_obligation(
                signed_net,
                str(target_ccy),
                nominal_payer=other_party,
                nominal_receiver=anchor_party,
            )
            net_payer: PartyReference | None = obl.payer
            net_receiver: PartyReference | None = obl.receiver
            net_mag = obl.magnitude
            net_dir = obl.direction_for(anchor_party)
        else:
            net_mag = abs(signed_net)
            net_dir = (
                CashFlowDirection.RECEIVE
                if signed_net > _ZERO
                else (CashFlowDirection.PAY if signed_net < _ZERO else CashFlowDirection.NEUTRAL)
            )
            net_payer = first.payer
            net_receiver = first.receiver

        preserved_gross.extend(included_in_set)
        instructions.append(
            NetPaymentInstruction(
                net_instruction_id=inst_id,
                netting_type=nt,
                currency=target_ccy,
                payment_date=pay_date,
                payer=net_payer,
                receiver=net_receiver,
                net_amount=net_mag,
                perspective_party=anchor_party,
                direction=net_dir,
                gross_inflows=gross_in,
                gross_outflows=gross_out,
                gross_cashflows=tuple(included_in_set),
                agreement_id=agreement_rule.agreement_id if agreement_rule is not None else None,
                instrument_id=first.instrument_id if nt is NettingType.INSTRUMENT_LEG else None,
                clearing_house_id=first.metadata.clearing_house_id if nt is NettingType.CLEARING else None,
                settlement_method=first.metadata.settlement_method,
                fx_conversions=tuple(fx_audits),
                modifies_payment_obligation=nt.modifies_payment_obligation,
            )
        )

    return NettingResult(
        netting_type=nt,
        agreement_id=agreement_rule.agreement_id if agreement_rule is not None else None,
        modifies_payment_obligation=nt.modifies_payment_obligation,
        net_instructions=tuple(instructions),
        preserved_gross_cashflows=tuple(preserved_gross),
        exclusions=tuple(exclusions),
    )


def net_instrument_legs(
    cashflows: Sequence[CashFlow],
    *,
    perspective_party: PartyReference | None = None,
    agreement_rule: NettingAgreementRule | None = None,
) -> NettingResult:
    """Convenience helper netting eligible same-instrument legs (e.g. fixed & floating legs of a swap)."""
    return execute_netting(
        cashflows,
        netting_type=NettingType.INSTRUMENT_LEG,
        agreement_rule=agreement_rule,
        perspective_party=perspective_party,
        instruction_id_prefix="NET-LEG",
    )

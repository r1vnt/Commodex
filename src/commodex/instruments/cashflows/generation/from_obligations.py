"""Cashflows from settlement obligations, and payment evidence matched against them.

Two directions across the settlement boundary:

* **In:** :func:`generate_from_settlement_obligations` turns the obligations a
  settlement convention evaluated (:class:`~commodex.core.conventions.settlement.CashObligation`
  and :class:`~commodex.core.conventions.settlement.PhysicalObligation`) into
  generation output. Cash obligations become confirmed cashflows. Physical ones
  become non-monetary delivery outcomes, because a commodity transfer is never
  a cashflow. :class:`SettlementObligationHandler` plugs this into
  :class:`~.engine.CashFlowGenerationEngine` as a custom source.
* **Back:** :func:`match_payment_evidence` matches external payment records to
  generated cashflows by cashflow id, then by obligation id. A payment is
  settlement evidence only: it never creates an obligation, matched or not.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ....core.conventions.settlement import CashObligation, PhysicalObligation, SettlementObligation
from ...base.protocols import InstrumentProtocol
from ..amounts import AnyCashFlowAmount, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..direction import direction_for_party
from ..enums import CashFlowStatus, CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, ObligationId
from ..references import PartyReference
from .context import CashFlowContext
from .enums import CashFlowGenerationSource, DiagnosticSeverity, NonMonetaryOutcomeKind
from .incremental import stable_cashflow_id
from .inputs import ExternalPaymentInput
from .result import GenerationDiagnostic, NonMonetaryOutcome, SettlementEvidenceRecord
from .sources import ZERO, GenerationScope, SourceOutput

__all__ = [
    "SettlementObligationHandler",
    "generate_from_settlement_obligations",
    "match_payment_evidence",
]

_SOURCE = CashFlowGenerationSource.SETTLEMENT_OBLIGATION
_EXTERNAL = CashFlowGenerationSource.EXTERNAL_PAYMENT_RECORD


def _party(party_id: str, parties: dict[str, PartyReference]) -> PartyReference:
    return parties.get(party_id) or PartyReference(party_id=party_id)


def generate_from_settlement_obligations(
    obligations: Iterable[SettlementObligation],
    scope: GenerationScope,
    *,
    cashflow_type: CashFlowType = CashFlowType.FINAL_SETTLEMENT,
    economic_purpose: EconomicPurpose | None = None,
    parties: Sequence[PartyReference] = (),
) -> SourceOutput:
    """Cash obligations into cashflows, physical obligations into delivery outcomes.

    ``parties`` supplies full references (roles, LEIs, accounts) for the bare
    party ids that settlement obligations carry; unknown ids become plain
    references. Ids are stable per obligation id, so re-running a settlement
    reconciles instead of duplicating.
    """
    known = {p.party_id: p for p in parties}
    out = SourceOutput()
    for ob in obligations:
        if not isinstance(ob, SettlementObligation):
            raise TypeError(f"Expected a settlement obligation, got {type(ob).__name__}")
        cf_id = stable_cashflow_id(scope.instrument_id, _SOURCE, ob.obligation_id)
        obl_id = ObligationId(ob.obligation_id)
        if isinstance(ob, PhysicalObligation):
            out.non_monetary_outcomes.append(NonMonetaryOutcome(
                outcome_id=f"NM-SETTLE-{ob.obligation_id}",
                kind=NonMonetaryOutcomeKind.PHYSICAL_DELIVERY,
                source=_SOURCE,
                description=(
                    f"Delivery of {ob.commodity_id} from {ob.payer_id} to {ob.receiver_id} at {ob.delivery_location}"
                ),
                quantity=ob.quantity,
                unit=ob.quantity_unit,
                related_obligation_id=obl_id,
            ))
            continue
        if not isinstance(ob, CashObligation):
            raise TypeError(f"Unsupported settlement obligation {type(ob).__name__}")
        curr = CurrencyCode(ob.currency)
        payer, receiver = _party(ob.payer_id, known), _party(ob.receiver_id, known)
        magnitude = abs(scope.round_amount(ob.amount, curr))
        amount: AnyCashFlowAmount = (
            ZeroAmount(currency=curr) if magnitude == ZERO else KnownAmount(value=magnitude, currency=curr)
        )
        out.cashflows.append(CashFlow(
            cashflow_id=cf_id,
            instrument_id=scope.instrument_id,
            cashflow_type=cashflow_type,
            economic_purpose=economic_purpose,
            amount=amount,
            currency=curr,
            direction=direction_for_party(scope.perspective(payer), payer=payer, receiver=receiver),
            payment_date=ob.due_date,
            payer=payer,
            receiver=receiver,
            obligation_id=obl_id,
            status=CashFlowStatus.CONFIRMED,
            metadata=scope.metadata(_SOURCE, {
                "contract_id": ob.contract_id,
                "settlement_convention_id": str(ob.convention_id),
                "settlement_convention_version": str(ob.reference_version),
            }),
        ))
    return out


class SettlementObligationHandler:
    """Engine plug-in that emits cashflows for a fixed set of settlement obligations.

    The engine's handler interface carries cashflows only, so physical
    obligations are skipped here. Call
    :func:`generate_from_settlement_obligations` directly to get their
    non-monetary outcomes too.
    """

    def __init__(
        self,
        obligations: Iterable[SettlementObligation],
        *,
        cashflow_type: CashFlowType = CashFlowType.FINAL_SETTLEMENT,
        parties: Sequence[PartyReference] = (),
    ) -> None:
        self._obligations = tuple(obligations)
        self._cashflow_type = cashflow_type
        self._parties = tuple(parties)

    @property
    def source(self) -> CashFlowGenerationSource:
        return _SOURCE

    def produce(self, instrument: InstrumentProtocol, context: CashFlowContext) -> tuple[CashFlow, ...]:
        scope = GenerationScope.for_instrument(instrument, context)
        output = generate_from_settlement_obligations(
            self._obligations, scope, cashflow_type=self._cashflow_type, parties=self._parties,
        )
        return tuple(output.cashflows)


def match_payment_evidence(
    records: Iterable[ExternalPaymentInput],
    cashflows: Iterable[CashFlow],
) -> tuple[tuple[SettlementEvidenceRecord, ...], tuple[GenerationDiagnostic, ...]]:
    """Match each payment to a cashflow by target cashflow id, else by target obligation id.

    Unmatched payments are kept as unmatched evidence with a warning. A matched
    payment in a different currency is kept with a warning. No record ever
    creates an obligation.
    """
    flows = list(cashflows)
    by_id: dict[CashFlowId, CashFlow] = {cf.cashflow_id: cf for cf in flows}
    by_obl: dict[ObligationId, CashFlow] = {cf.obligation_id: cf for cf in flows if cf.obligation_id is not None}
    evidence: list[SettlementEvidenceRecord] = []
    diagnostics: list[GenerationDiagnostic] = []
    for ext in records:
        curr = CurrencyCode(str(ext.currency))
        matched: CashFlow | None = None
        if ext.target_cashflow_id is not None:
            matched = by_id.get(ext.target_cashflow_id)
        if matched is None and ext.target_obligation_id is not None:
            matched = by_obl.get(ext.target_obligation_id)

        if matched is None:
            diagnostics.append(GenerationDiagnostic(
                code="UNMATCHED_EXTERNAL_PAYMENT",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"External payment {ext.payment_id} ({ext.amount} {curr}) could not be matched to an "
                    "existing obligation; recorded as unmatched settlement evidence without creating a new obligation"
                ),
                source=_EXTERNAL,
            ))
            evidence.append(SettlementEvidenceRecord(
                payment_id=ext.payment_id,
                amount=ext.amount,
                currency=curr,
                payment_date=ext.payment_date,
                matched=False,
                creates_new_obligation=False,
                notes="Unmatched external payment evidence",
            ))
            continue
        if matched.currency != curr:
            diagnostics.append(GenerationDiagnostic(
                code="PAYMENT_CURRENCY_MISMATCH",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"External payment {ext.payment_id} currency ({curr}) differs from target "
                    f"cashflow {matched.cashflow_id} currency ({matched.currency})"
                ),
                source=_EXTERNAL,
                related_cashflow_id=matched.cashflow_id,
            ))
        evidence.append(SettlementEvidenceRecord(
            payment_id=ext.payment_id,
            amount=ext.amount,
            currency=curr,
            payment_date=ext.payment_date,
            matched_cashflow_id=matched.cashflow_id,
            matched_obligation_id=matched.obligation_id,
            matched=True,
            creates_new_obligation=False,
            notes=ext.external_reference,
        ))
    return tuple(evidence), tuple(diagnostics)


"""Central incremental, idempotent cashflow generation engine integrating all eight generation sources."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from ...base.protocols import InstrumentProtocol
from ..amounts import (
    AnyCashFlowAmount,
    ConditionalAmount,
    EstimatedAmount,
    FormulaAmount,
    KnownAmount,
    ProjectedAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..currency.rounding import RoundingLevel
from ..direction import direction_for_party, resolve_signed_obligation
from ..enums import (
    AmountCertainty,
    CalculationStatus,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import (
    CashFlowId,
    CommodityId,
    CurrencyCode,
    InstrumentId,
    LegId,
    LocationId,
    ObligationId,
    SpecificationVersion,
)
from ..metadata import CashFlowMetadata, DateWindow
from ..resolution import resolve_payoff_result_to_cashflow
from ..status import CashFlowState
from .context import CashFlowContext
from .enums import (
    CashFlowGenerationSource,
    DiagnosticSeverity,
    NonMonetaryOutcomeKind,
)
from .incremental import reconcile_incremental_generation, stable_cashflow_id
from .protocols import CashFlowGenerator, SourceCashFlowHandler
from .result import (
    CashFlowGenerationResult,
    GenerationDiagnostic,
    NonMonetaryOutcome,
    RequiredLifecycleEvent,
    RequiredObservation,
    SettlementEvidenceRecord,
    UnresolvedScheduleEntry,
)

__all__ = ("CashFlowGenerationEngine",)

_ZERO = Decimal("0")


def _extract_specification_version(
    instrument: InstrumentProtocol,
    context: CashFlowContext,
) -> SpecificationVersion | None:
    if context.specification_version is not None:
        return context.specification_version
    terms = instrument.get_terms() if hasattr(instrument, "get_terms") else None
    spec_ref = getattr(terms, "specification_reference", None)
    if spec_ref is not None:
        ver = getattr(spec_ref, "version", None)
        if ver is not None:
            return SpecificationVersion(str(ver))
    return None


def _round_cashflow_amount(value: Decimal, currency: CurrencyCode, context: CashFlowContext) -> Decimal:
    if context.rounding_schedule is None:
        return value
    rec = context.rounding_schedule.apply(RoundingLevel.INDIVIDUAL_CASHFLOW, value, currency=currency)
    return rec.rounded_value


class CashFlowGenerationEngine:
    """Instrument-independent, deterministic, incremental cashflow generation engine.

    Implements :class:`CashFlowGenerator` and orchestrates all eight supported generation sources:
    payoff outcomes, lifecycle events, payment schedules, physical delivery obligations, exercise
    outcomes, contractual formulas, external payment records (settlement evidence only), and
    revised observations.
    """

    def __init__(self, *, handlers: Sequence[SourceCashFlowHandler] = ()) -> None:
        self._handlers: tuple[SourceCashFlowHandler, ...] = tuple(handlers)

    def generate(
        self,
        instrument: InstrumentProtocol,
        context: CashFlowContext,
    ) -> CashFlowGenerationResult:
        """Generate and incrementally reconcile cashflows for `instrument` under `context`."""
        if not isinstance(context, CashFlowContext):
            raise TypeError(f"Expected CashFlowContext, got {type(context).__name__}")

        inst_id = InstrumentId(str(instrument.instrument_id))
        inst_version = str(instrument.version)
        spec_version = _extract_specification_version(instrument, context)

        candidates: list[CashFlow] = []
        unresolved_schedules: list[UnresolvedScheduleEntry] = []
        required_observations: list[RequiredObservation] = []
        required_events: list[RequiredLifecycleEvent] = []
        non_monetary: list[NonMonetaryOutcome] = []
        diagnostics: list[GenerationDiagnostic] = []
        cancelled_obligations: set[ObligationId] = set(context.cancelled_obligation_ids)

        def _base_meta(source: CashFlowGenerationSource, extra: dict[str, object] | None = None) -> CashFlowMetadata:
            attrs: dict[str, object] = {
                "generation_source": source.value,
                "instrument_version": inst_version,
            }
            if extra:
                attrs.update(extra)
            return CashFlowMetadata(
                calculated_at=context.evaluation_time,
                source_specification_version=spec_version,
                attributes=attrs,
            )

        # ------------------------------------------------------------------
        # 1. Payoff outcomes -> Monetary obligations
        # ------------------------------------------------------------------
        for po in context.payoff_outcomes:
            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.PAYOFF_OUTCOME, po.obligation_key, leg_id=po.leg_id)
            obl_id = (
                po.obligation_id
                if po.obligation_id is None or isinstance(po.obligation_id, ObligationId)
                else ObligationId(str(po.obligation_id))
            )
            cf = resolve_payoff_result_to_cashflow(
                po.payoff_result,
                cashflow_id=cf_id,
                instrument_id=inst_id,
                cashflow_type=po.cashflow_type,
                currency=po.currency,
                payment_date=po.payment_date,
                nominal_payer=po.nominal_payer,
                nominal_receiver=po.nominal_receiver,
                perspective_party=context.perspective_party,
                payoff_reference=po.payoff_reference,
                formula=po.formula,
                determination_date=po.determination_date,
                accrual_start=po.accrual_start,
                accrual_end=po.accrual_end,
                leg_id=po.leg_id,
                obligation_id=obl_id,
                economic_purpose=po.economic_purpose,
                scenario_id=po.scenario_id,
                metadata=_base_meta(CashFlowGenerationSource.PAYOFF_OUTCOME),
            )
            candidates.append(cf)
            for obs_key in (*po.payoff_result.unresolved_requirements, *po.required_observations):
                required_observations.append(
                    RequiredObservation(
                        observation_key=obs_key,
                        source=CashFlowGenerationSource.PAYOFF_OUTCOME,
                        related_cashflow_id=cf_id,
                        related_obligation_id=obl_id,
                    )
                )
            if po.non_monetary_description is not None:
                non_monetary.append(
                    NonMonetaryOutcome(
                        outcome_id=f"NM-{cf_id}",
                        kind=po.non_monetary_kind or NonMonetaryOutcomeKind.OTHER,
                        source=CashFlowGenerationSource.PAYOFF_OUTCOME,
                        description=po.non_monetary_description,
                        related_obligation_id=obl_id,
                        related_cashflow_id=cf_id,
                    )
                )

        # ------------------------------------------------------------------
        # 2. Lifecycle events -> Event-triggered cashflows & cancellations
        # ------------------------------------------------------------------
        for le in context.lifecycle_events:
            if le.event_occurred and le.cancels_obligation_id is not None:
                cancel_oid = (
                    le.cancels_obligation_id
                    if isinstance(le.cancels_obligation_id, ObligationId)
                    else ObligationId(str(le.cancels_obligation_id))
                )
                cancelled_obligations.add(cancel_oid)
                diagnostics.append(
                    GenerationDiagnostic(
                        code="OBLIGATION_CANCELLED_BY_EVENT",
                        severity=DiagnosticSeverity.INFO,
                        message=f"Lifecycle event {le.event_id} ({le.event_type}) cancelled obligation {cancel_oid}",
                        source=CashFlowGenerationSource.LIFECYCLE_EVENT,
                    )
                )
                if le.amount is None:
                    continue

            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.LIFECYCLE_EVENT, le.obligation_key, leg_id=le.leg_id)
            curr = CurrencyCode(str(le.currency))
            obl_id = (
                le.obligation_id
                if le.obligation_id is None or isinstance(le.obligation_id, ObligationId)
                else ObligationId(str(le.obligation_id))
            )
            persp = context.perspective_party if context.perspective_party is not None else le.payer
            direction = direction_for_party(persp, payer=le.payer, receiver=le.receiver)

            if not le.event_occurred:
                required_events.append(
                    RequiredLifecycleEvent(
                        event_type=le.event_type,
                        source=CashFlowGenerationSource.LIFECYCLE_EVENT,
                        related_cashflow_id=cf_id,
                        related_obligation_id=obl_id,
                        description=le.description,
                    )
                )
                if_true: AnyCashFlowAmount | None = None
                if le.amount is not None:
                    mag = abs(_round_cashflow_amount(le.amount, curr, context))
                    if_true = ZeroAmount(currency=curr) if mag == _ZERO else KnownAmount(value=mag, currency=curr)
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=le.cashflow_type,
                        economic_purpose=le.economic_purpose,
                        amount=ConditionalAmount(
                            currency=curr,
                            condition_expression=f"lifecycle_event_occurred:{le.event_type}",
                            if_true_amount=if_true,
                            if_false_amount=ZeroAmount(currency=curr),
                            outstanding_inputs=(f"lifecycle_event:{le.event_type}",),
                        ),
                        currency=curr,
                        direction=direction,
                        payment_date=le.payment_date,
                        payer=le.payer,
                        receiver=le.receiver,
                        leg_id=LegId(str(le.leg_id)) if le.leg_id is not None else None,
                        obligation_id=obl_id,
                        lifecycle_event_id=le.event_id,
                        status=CashFlowStatus.UNRESOLVED,
                        state=CashFlowState(
                            calculation_status=CalculationStatus.UNRESOLVED,
                            obligation_status=ObligationStatus.CONDITIONAL,
                        ),
                        metadata=_base_meta(CashFlowGenerationSource.LIFECYCLE_EVENT, {"event_type": le.event_type}),
                    )
                )
            elif le.amount is None:
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=le.cashflow_type,
                        economic_purpose=le.economic_purpose,
                        amount=UnresolvedAmount(
                            currency=curr,
                            outstanding_inputs=(f"event_amount:{le.event_type}",),
                            unresolved_reason=f"Lifecycle event {le.event_type} occurred without determined monetary amount",
                        ),
                        currency=curr,
                        direction=direction,
                        payment_date=le.payment_date,
                        payer=le.payer,
                        receiver=le.receiver,
                        leg_id=LegId(str(le.leg_id)) if le.leg_id is not None else None,
                        obligation_id=obl_id,
                        lifecycle_event_id=le.event_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.LIFECYCLE_EVENT, {"event_type": le.event_type}),
                    )
                )
            else:
                rounded = _round_cashflow_amount(le.amount, curr, context)
                obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=le.payer, nominal_receiver=le.receiver)
                amt_obj: AnyCashFlowAmount = (
                    ZeroAmount(currency=curr) if obl.magnitude == _ZERO else KnownAmount(value=obl.magnitude, currency=curr)
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=le.cashflow_type,
                        economic_purpose=le.economic_purpose,
                        amount=amt_obj,
                        currency=curr,
                        direction=obl.direction_for(persp),
                        payment_date=le.payment_date,
                        determination_date=le.event_date,
                        payer=obl.payer,
                        receiver=obl.receiver,
                        leg_id=LegId(str(le.leg_id)) if le.leg_id is not None else None,
                        obligation_id=obl_id,
                        lifecycle_event_id=le.event_id,
                        status=CashFlowStatus.CONFIRMED,
                        metadata=_base_meta(CashFlowGenerationSource.LIFECYCLE_EVENT, {"event_type": le.event_type}),
                    )
                )

        # ------------------------------------------------------------------
        # 3. Payment schedules -> Periodic contractual payments
        # ------------------------------------------------------------------
        for sp in context.payment_schedule_entries:
            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.PAYMENT_SCHEDULE, sp.schedule_key, leg_id=sp.leg_id)
            curr = CurrencyCode(str(sp.currency))
            obl_id = (
                sp.obligation_id
                if sp.obligation_id is None or isinstance(sp.obligation_id, ObligationId)
                else ObligationId(str(sp.obligation_id))
            )
            persp = context.perspective_party if context.perspective_party is not None else sp.payer
            direction = direction_for_party(persp, payer=sp.payer, receiver=sp.receiver)

            if sp.payment_date is None or sp.amount is None:
                reason = sp.unresolved_date_reason or (
                    "Unresolved payment date" if sp.payment_date is None else "Unresolved scheduled payment amount"
                )
                unresolved_schedules.append(
                    UnresolvedScheduleEntry(
                        schedule_key=sp.schedule_key,
                        reason=reason,
                        related_cashflow_id=cf_id,
                        missing_inputs=sp.outstanding_inputs,
                    )
                )
                for obs_key in sp.outstanding_inputs:
                    required_observations.append(
                        RequiredObservation(
                            observation_key=obs_key,
                            source=CashFlowGenerationSource.PAYMENT_SCHEDULE,
                            related_cashflow_id=cf_id,
                            related_obligation_id=obl_id,
                        )
                    )
                amt_obj = UnresolvedAmount(
                    currency=curr,
                    outstanding_inputs=sp.outstanding_inputs or ("scheduled_payment_input",),
                    unresolved_reason=reason,
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=sp.cashflow_type,
                        economic_purpose=sp.economic_purpose,
                        amount=amt_obj,
                        currency=curr,
                        direction=direction,
                        payment_date=sp.payment_date,
                        accrual_start=sp.accrual_start,
                        accrual_end=sp.accrual_end,
                        payer=sp.payer,
                        receiver=sp.receiver,
                        leg_id=LegId(str(sp.leg_id)) if sp.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.PAYMENT_SCHEDULE, {"schedule_key": sp.schedule_key}),
                    )
                )
            else:
                rounded = _round_cashflow_amount(sp.amount, curr, context)
                obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=sp.payer, nominal_receiver=sp.receiver)
                if sp.certainty is AmountCertainty.PROJECTED:
                    amt_obj = ProjectedAmount(value=obl.magnitude, currency=curr)
                    cf_status = CashFlowStatus.PROJECTED
                elif sp.certainty is AmountCertainty.ESTIMATED:
                    amt_obj = EstimatedAmount(value=obl.magnitude, currency=curr, assumptions=())
                    cf_status = CashFlowStatus.INDICATIVE
                elif obl.magnitude == _ZERO:
                    amt_obj = ZeroAmount(currency=curr)
                    cf_status = CashFlowStatus.CONFIRMED
                else:
                    amt_obj = KnownAmount(value=obl.magnitude, currency=curr)
                    cf_status = CashFlowStatus.SCHEDULED
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=sp.cashflow_type,
                        economic_purpose=sp.economic_purpose,
                        amount=amt_obj,
                        currency=curr,
                        direction=obl.direction_for(persp),
                        payment_date=sp.payment_date,
                        accrual_start=sp.accrual_start,
                        accrual_end=sp.accrual_end,
                        payer=obl.payer,
                        receiver=obl.receiver,
                        leg_id=LegId(str(sp.leg_id)) if sp.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=cf_status,
                        metadata=_base_meta(CashFlowGenerationSource.PAYMENT_SCHEDULE, {"schedule_key": sp.schedule_key}),
                    )
                )

        # ------------------------------------------------------------------
        # 4. Delivery obligations -> Physical purchase/sale consideration + non-monetary transfer
        # ------------------------------------------------------------------
        for do in context.delivery_obligations:
            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.DELIVERY_OBLIGATION, do.delivery_key, leg_id=do.leg_id)
            curr = CurrencyCode(str(do.currency))
            obl_id = (
                do.obligation_id
                if do.obligation_id is None or isinstance(do.obligation_id, ObligationId)
                else ObligationId(str(do.obligation_id))
            )
            persp = context.perspective_party if context.perspective_party is not None else do.buyer

            # Preserve the physical commodity transfer as a non-monetary outcome
            non_monetary.append(
                NonMonetaryOutcome(
                    outcome_id=f"NM-DELIV-{do.delivery_key}",
                    kind=NonMonetaryOutcomeKind.PHYSICAL_DELIVERY,
                    source=CashFlowGenerationSource.DELIVERY_OBLIGATION,
                    description=f"Physical delivery of {do.commodity_id} ({do.delivery_key})",
                    quantity=do.delivered_quantity,
                    unit=do.quantity_unit,
                    related_obligation_id=obl_id,
                    related_cashflow_id=cf_id,
                )
            )

            deliv_meta = replace(
                _base_meta(
                    CashFlowGenerationSource.DELIVERY_OBLIGATION,
                    {"delivery_key": do.delivery_key, "quantity_unit": do.quantity_unit},
                ),
                commodity_id=CommodityId(str(do.commodity_id)),
                delivery_location_id=LocationId(str(do.location_id)) if do.location_id is not None else None,
                delivery_period=(
                    DateWindow(do.delivery_start, do.delivery_end)
                    if do.delivery_start is not None and do.delivery_end is not None
                    else None
                ),
            )

            if not do.delivery_confirmed:
                required_events.append(
                    RequiredLifecycleEvent(
                        event_type="delivery_confirmation",
                        source=CashFlowGenerationSource.DELIVERY_OBLIGATION,
                        related_cashflow_id=cf_id,
                        related_obligation_id=obl_id,
                        description=f"Awaiting delivery confirmation for {do.delivery_key}",
                    )
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=do.cashflow_type,
                        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                        amount=ConditionalAmount(
                            currency=curr,
                            condition_expression=f"delivery_confirmed:{do.delivery_key}",
                            if_false_amount=ZeroAmount(currency=curr),
                            outstanding_inputs=("delivery_confirmation",),
                        ),
                        currency=curr,
                        direction=direction_for_party(persp, payer=do.buyer, receiver=do.seller),
                        payment_date=do.payment_date,
                        payer=do.buyer,
                        receiver=do.seller,
                        leg_id=LegId(str(do.leg_id)) if do.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=deliv_meta,
                    )
                )
            elif do.delivered_quantity is None or do.unit_price is None:
                missing = list(do.missing_observations)
                if do.delivered_quantity is None and "delivered_quantity" not in missing:
                    missing.append("delivered_quantity")
                if do.unit_price is None and "unit_price" not in missing:
                    missing.append("unit_price")
                for mk in missing:
                    required_observations.append(
                        RequiredObservation(
                            observation_key=mk,
                            source=CashFlowGenerationSource.DELIVERY_OBLIGATION,
                            related_cashflow_id=cf_id,
                            related_obligation_id=obl_id,
                        )
                    )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=do.cashflow_type,
                        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                        amount=UnresolvedAmount(
                            currency=curr,
                            outstanding_inputs=tuple(missing),
                            unresolved_reason=f"Missing physical delivery inputs: {', '.join(missing)}",
                        ),
                        currency=curr,
                        direction=direction_for_party(persp, payer=do.buyer, receiver=do.seller),
                        payment_date=do.payment_date,
                        payer=do.buyer,
                        receiver=do.seller,
                        leg_id=LegId(str(do.leg_id)) if do.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=deliv_meta,
                    )
                )
            else:
                if context.rounding_schedule is not None:
                    cons_res = context.rounding_schedule.compute_consideration(
                        do.delivered_quantity, do.unit_price, currency=curr
                    )
                    gross = cons_res.final_amount
                else:
                    gross = do.delivered_quantity * do.unit_price

                obl = resolve_signed_obligation(gross, str(curr), nominal_payer=do.buyer, nominal_receiver=do.seller)
                amt_obj = (
                    ZeroAmount(currency=curr)
                    if obl.magnitude == _ZERO
                    else KnownAmount(value=obl.magnitude, currency=curr)
                )
                cf_status = CashFlowStatus.PROVISIONAL if do.is_provisional else CashFlowStatus.CONFIRMED
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=CashFlowType.PROVISIONAL_PAYMENT if do.is_provisional else do.cashflow_type,
                        economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                        amount=amt_obj,
                        currency=curr,
                        direction=obl.direction_for(persp),
                        payment_date=do.payment_date,
                        payer=obl.payer,
                        receiver=obl.receiver,
                        leg_id=LegId(str(do.leg_id)) if do.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=cf_status,
                        metadata=deliv_meta,
                    )
                )

        # ------------------------------------------------------------------
        # 5. Exercise outcomes -> Cash settlement / rebate / premium or non-monetary position
        # ------------------------------------------------------------------
        for ex in context.exercise_outcomes:
            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.EXERCISE_OUTCOME, ex.exercise_key, leg_id=ex.leg_id)
            curr = CurrencyCode(str(ex.currency))
            obl_id = (
                ex.obligation_id
                if ex.obligation_id is None or isinstance(ex.obligation_id, ObligationId)
                else ObligationId(str(ex.obligation_id))
            )
            persp = context.perspective_party if context.perspective_party is not None else ex.holder

            if ex.settlement_is_physical_or_position:
                non_monetary.append(
                    NonMonetaryOutcome(
                        outcome_id=f"NM-EX-{ex.exercise_key}",
                        kind=NonMonetaryOutcomeKind.POSITION_ESTABLISHMENT,
                        source=CashFlowGenerationSource.EXERCISE_OUTCOME,
                        description=ex.resulting_position_description or f"Exercise into non-monetary position ({ex.exercise_key})",
                        related_obligation_id=obl_id,
                        related_cashflow_id=cf_id if ex.cash_settlement_amount is not None else None,
                    )
                )
                if ex.cash_settlement_amount is None:
                    continue

            if not ex.exercise_confirmed:
                required_events.append(
                    RequiredLifecycleEvent(
                        event_type="exercise_confirmation",
                        source=CashFlowGenerationSource.EXERCISE_OUTCOME,
                        related_cashflow_id=cf_id,
                        related_obligation_id=obl_id,
                        description=f"Awaiting exercise confirmation for {ex.exercise_key}",
                    )
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=ex.cashflow_type,
                        amount=ConditionalAmount(
                            currency=curr,
                            condition_expression=f"exercise_confirmed:{ex.exercise_key}",
                            if_false_amount=ZeroAmount(currency=curr),
                            outstanding_inputs=("exercise_confirmation",),
                        ),
                        currency=curr,
                        direction=direction_for_party(persp, payer=ex.writer, receiver=ex.holder),
                        payment_date=ex.payment_date,
                        payer=ex.writer,
                        receiver=ex.holder,
                        leg_id=LegId(str(ex.leg_id)) if ex.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.EXERCISE_OUTCOME, {"exercise_key": ex.exercise_key}),
                    )
                )
            elif ex.cash_settlement_amount is None:
                for mk in ex.missing_observations or ("exercise_settlement_price",):
                    required_observations.append(
                        RequiredObservation(
                            observation_key=mk,
                            source=CashFlowGenerationSource.EXERCISE_OUTCOME,
                            related_cashflow_id=cf_id,
                            related_obligation_id=obl_id,
                        )
                    )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=ex.cashflow_type,
                        amount=UnresolvedAmount(
                            currency=curr,
                            outstanding_inputs=ex.missing_observations or ("exercise_settlement_price",),
                            unresolved_reason="Confirmed exercise awaiting settlement determination",
                        ),
                        currency=curr,
                        direction=direction_for_party(persp, payer=ex.writer, receiver=ex.holder),
                        payment_date=ex.payment_date,
                        payer=ex.writer,
                        receiver=ex.holder,
                        leg_id=LegId(str(ex.leg_id)) if ex.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.EXERCISE_OUTCOME, {"exercise_key": ex.exercise_key}),
                    )
                )
            else:
                rounded = _round_cashflow_amount(ex.cash_settlement_amount, curr, context)
                obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=ex.writer, nominal_receiver=ex.holder)
                amt_obj = (
                    ZeroAmount(currency=curr) if obl.magnitude == _ZERO else KnownAmount(value=obl.magnitude, currency=curr)
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=ex.cashflow_type,
                        amount=amt_obj,
                        currency=curr,
                        direction=obl.direction_for(persp),
                        payment_date=ex.payment_date,
                        payer=obl.payer,
                        receiver=obl.receiver,
                        leg_id=LegId(str(ex.leg_id)) if ex.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.CONFIRMED,
                        metadata=_base_meta(CashFlowGenerationSource.EXERCISE_OUTCOME, {"exercise_key": ex.exercise_key}),
                    )
                )

        # ------------------------------------------------------------------
        # 6. Contractual formulas -> Fixed, floating, or contingent amounts
        # ------------------------------------------------------------------
        for fm in context.contractual_formulas:
            cf_id = stable_cashflow_id(inst_id, CashFlowGenerationSource.CONTRACTUAL_FORMULA, fm.formula_key, leg_id=fm.leg_id)
            curr = CurrencyCode(str(fm.currency))
            obl_id = (
                fm.obligation_id
                if fm.obligation_id is None or isinstance(fm.obligation_id, ObligationId)
                else ObligationId(str(fm.obligation_id))
            )
            persp = context.perspective_party if context.perspective_party is not None else fm.payer
            direction = direction_for_party(persp, payer=fm.payer, receiver=fm.receiver)

            if fm.is_conditional and fm.condition_satisfied is None:
                for obs_key in fm.outstanding_inputs:
                    required_observations.append(
                        RequiredObservation(
                            observation_key=obs_key,
                            source=CashFlowGenerationSource.CONTRACTUAL_FORMULA,
                            related_cashflow_id=cf_id,
                            related_obligation_id=obl_id,
                        )
                    )
                if_true = None
                if fm.evaluated_amount is not None:
                    mag = abs(_round_cashflow_amount(fm.evaluated_amount, curr, context))
                    if_true = ZeroAmount(currency=curr) if mag == _ZERO else KnownAmount(value=mag, currency=curr)
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=fm.cashflow_type,
                        economic_purpose=fm.economic_purpose,
                        amount=ConditionalAmount(
                            currency=curr,
                            condition_expression=fm.condition_expression or fm.formula_expression,
                            formula=fm.formula_expression,
                            if_true_amount=if_true,
                            if_false_amount=ZeroAmount(currency=curr),
                            outstanding_inputs=fm.outstanding_inputs or ("contractual_condition",),
                        ),
                        currency=curr,
                        direction=direction,
                        payment_date=fm.payment_date,
                        payer=fm.payer,
                        receiver=fm.receiver,
                        leg_id=LegId(str(fm.leg_id)) if fm.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.CONTRACTUAL_FORMULA, {"formula_key": fm.formula_key}),
                    )
                )
            elif fm.is_conditional and fm.condition_satisfied is False:
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=fm.cashflow_type,
                        economic_purpose=fm.economic_purpose,
                        amount=ZeroAmount(currency=curr, formula=fm.formula_expression),
                        currency=curr,
                        direction=direction,
                        payment_date=fm.payment_date,
                        payer=fm.payer,
                        receiver=fm.receiver,
                        leg_id=LegId(str(fm.leg_id)) if fm.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.CONFIRMED,
                        metadata=_base_meta(CashFlowGenerationSource.CONTRACTUAL_FORMULA, {"formula_key": fm.formula_key}),
                    )
                )
            elif fm.evaluated_amount is None:
                for obs_key in fm.outstanding_inputs:
                    required_observations.append(
                        RequiredObservation(
                            observation_key=obs_key,
                            source=CashFlowGenerationSource.CONTRACTUAL_FORMULA,
                            related_cashflow_id=cf_id,
                            related_obligation_id=obl_id,
                        )
                    )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=fm.cashflow_type,
                        economic_purpose=fm.economic_purpose,
                        amount=FormulaAmount(
                            currency=curr,
                            formula=fm.formula_expression,
                            outstanding_inputs=fm.outstanding_inputs,
                        ),
                        currency=curr,
                        direction=direction,
                        payment_date=fm.payment_date,
                        payer=fm.payer,
                        receiver=fm.receiver,
                        leg_id=LegId(str(fm.leg_id)) if fm.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.UNRESOLVED,
                        metadata=_base_meta(CashFlowGenerationSource.CONTRACTUAL_FORMULA, {"formula_key": fm.formula_key}),
                    )
                )
            else:
                rounded = _round_cashflow_amount(fm.evaluated_amount, curr, context)
                obl = resolve_signed_obligation(rounded, str(curr), nominal_payer=fm.payer, nominal_receiver=fm.receiver)
                amt_obj = (
                    ZeroAmount(currency=curr, formula=fm.formula_expression)
                    if obl.magnitude == _ZERO
                    else KnownAmount(value=obl.magnitude, currency=curr, formula=fm.formula_expression)
                )
                candidates.append(
                    CashFlow(
                        cashflow_id=cf_id,
                        instrument_id=inst_id,
                        cashflow_type=fm.cashflow_type,
                        economic_purpose=fm.economic_purpose,
                        amount=amt_obj,
                        currency=curr,
                        direction=obl.direction_for(persp),
                        payment_date=fm.payment_date,
                        payer=obl.payer,
                        receiver=obl.receiver,
                        leg_id=LegId(str(fm.leg_id)) if fm.leg_id is not None else None,
                        obligation_id=obl_id,
                        status=CashFlowStatus.CONFIRMED,
                        metadata=_base_meta(CashFlowGenerationSource.CONTRACTUAL_FORMULA, {"formula_key": fm.formula_key}),
                    )
                )

        # Custom plugin source handlers
        for handler in self._handlers:
            candidates.extend(handler.produce(instrument, context))

        # ------------------------------------------------------------------
        # 7. Incremental & idempotent reconciliation (also handles Revised Observations & Cancellations)
        # ------------------------------------------------------------------
        for rev in context.revised_observations:
            known_ids = {c.cashflow_id for c in candidates} | {p.cashflow_id for p in context.prior_cashflows}
            if rev.prior_cashflow_id not in known_ids:
                diagnostics.append(
                    GenerationDiagnostic(
                        code="REVISED_OBSERVATION_TARGET_MISSING",
                        severity=DiagnosticSeverity.WARNING,
                        message=f"Revised observation {rev.revision_key!r} references unknown cashflow {rev.prior_cashflow_id}",
                        source=CashFlowGenerationSource.REVISED_OBSERVATION,
                        related_cashflow_id=rev.prior_cashflow_id,
                    )
                )

        reconciled, diff = reconcile_incremental_generation(
            candidates,
            context.prior_cashflows,
            cancelled_obligation_ids=frozenset(cancelled_obligations),
            revised_observations=context.revised_observations,
            perspective_party=context.perspective_party,
        )

        # ------------------------------------------------------------------
        # 8. External payment records -> Settlement evidence ONLY (never a new economic obligation!)
        # ------------------------------------------------------------------
        by_id: dict[CashFlowId, CashFlow] = {cf.cashflow_id: cf for cf in reconciled}
        by_obl: dict[ObligationId, CashFlow] = {
            cf.obligation_id: cf for cf in reconciled if cf.obligation_id is not None
        }
        settlement_evidence: list[SettlementEvidenceRecord] = []
        for ext in context.external_payment_records:
            curr = CurrencyCode(str(ext.currency))
            matched_cf: CashFlow | None = None
            if ext.target_cashflow_id is not None:
                matched_cf = by_id.get(ext.target_cashflow_id)
            if matched_cf is None and ext.target_obligation_id is not None:
                matched_cf = by_obl.get(ext.target_obligation_id)

            if matched_cf is None:
                diagnostics.append(
                    GenerationDiagnostic(
                        code="UNMATCHED_EXTERNAL_PAYMENT",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"External payment {ext.payment_id} ({ext.amount} {curr}) could not be matched to an "
                            "existing obligation; recorded as unmatched settlement evidence without creating a new obligation"
                        ),
                        source=CashFlowGenerationSource.EXTERNAL_PAYMENT_RECORD,
                    )
                )
                settlement_evidence.append(
                    SettlementEvidenceRecord(
                        payment_id=ext.payment_id,
                        amount=ext.amount,
                        currency=curr,
                        payment_date=ext.payment_date,
                        matched=False,
                        creates_new_obligation=False,
                        notes="Unmatched external payment evidence",
                    )
                )
            else:
                if matched_cf.currency != curr:
                    diagnostics.append(
                        GenerationDiagnostic(
                            code="PAYMENT_CURRENCY_MISMATCH",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"External payment {ext.payment_id} currency ({curr}) differs from target "
                                f"cashflow {matched_cf.cashflow_id} currency ({matched_cf.currency})"
                            ),
                            source=CashFlowGenerationSource.EXTERNAL_PAYMENT_RECORD,
                            related_cashflow_id=matched_cf.cashflow_id,
                        )
                    )
                settlement_evidence.append(
                    SettlementEvidenceRecord(
                        payment_id=ext.payment_id,
                        amount=ext.amount,
                        currency=curr,
                        payment_date=ext.payment_date,
                        matched_cashflow_id=matched_cf.cashflow_id,
                        matched_obligation_id=matched_cf.obligation_id,
                        matched=True,
                        creates_new_obligation=False,
                        notes=ext.external_reference,
                    )
                )

        # ------------------------------------------------------------------
        # Partition reconciled cashflows cleanly into resolved, unresolved, and conditional
        # ------------------------------------------------------------------
        resolved_cfs: list[CashFlow] = []
        unresolved_cfs: list[CashFlow] = []
        conditional_cfs: list[CashFlow] = []

        for cf in reconciled:
            if cf.amount.certainty is AmountCertainty.CONDITIONAL or isinstance(cf.amount, ConditionalAmount):
                conditional_cfs.append(cf)
            elif cf.status is CashFlowStatus.UNRESOLVED or cf.amount.certainty in {
                AmountCertainty.UNRESOLVED,
                AmountCertainty.FORMULA,
                AmountCertainty.PARTIAL,
            }:
                unresolved_cfs.append(cf)
            else:
                resolved_cfs.append(cf)

        warnings = tuple(d for d in diagnostics if d.severity is DiagnosticSeverity.WARNING)

        return CashFlowGenerationResult(
            instrument_id=inst_id,
            instrument_version=inst_version,
            specification_version=spec_version,
            context=context,
            cashflows=tuple(resolved_cfs),
            unresolved_cashflows=tuple(unresolved_cfs),
            unresolved_schedules=tuple(unresolved_schedules),
            required_observations=tuple(required_observations),
            required_lifecycle_events=tuple(required_events),
            conditional_obligations=tuple(conditional_cfs),
            non_monetary_outcomes=tuple(non_monetary),
            settlement_evidence=tuple(settlement_evidence),
            warnings=warnings,
            diagnostics=tuple(diagnostics),
            reconciliation_diff=diff,
        )


# Protocol conformance assertion
_ENGINE_PROTO_CHECK: CashFlowGenerator = CashFlowGenerationEngine()

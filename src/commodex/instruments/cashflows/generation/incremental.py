"""Deterministic stable identifier generation and six-way incremental/idempotent cashflow reconciliation."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from ..amounts import KnownAmount, ZeroAmount
from ..base import CashFlow
from ..direction import resolve_signed_obligation
from ..enums import (
    AmountCertainty,
    CalculationStatus,
    CashFlowStatus,
    EconomicPurpose,
    ObligationStatus,
    RecordStatus,
)
from ..identifiers import CashFlowId, InstrumentId, LegId, ObligationId
from ..metadata import RevisionLink
from ..status import CashFlowState
from .enums import CashFlowGenerationSource, IncrementalChangeKind, RevisionHandlingMode
from .inputs import RevisedObservationInput
from .result import IncrementalDiffEntry, IncrementalGenerationDiff

__all__ = (
    "stable_cashflow_id",
    "are_economically_equivalent",
    "reconcile_incremental_generation",
)

_SAFE_TOKEN = re.compile(r"[^A-Za-z0-9_-]+")
_PROJECTION_CERTAINTIES = frozenset(
    {
        AmountCertainty.PROJECTED,
        AmountCertainty.ESTIMATED,
        AmountCertainty.PROVISIONAL,
        AmountCertainty.SCENARIO,
    }
)
_DEFINITIVE_CERTAINTIES = frozenset({AmountCertainty.KNOWN, AmountCertainty.ZERO})
_PROJECTION_STATUSES = frozenset(
    {
        CashFlowStatus.PROJECTED,
        CashFlowStatus.INDICATIVE,
        CashFlowStatus.PROVISIONAL,
    }
)


def stable_cashflow_id(
    instrument_id: InstrumentId | str,
    source: CashFlowGenerationSource | str,
    key: str,
    *,
    leg_id: LegId | str | None = None,
) -> CashFlowId:
    """Derive a deterministic, repeatable :class:`CashFlowId` independent of execution time."""
    src = source.value if isinstance(source, CashFlowGenerationSource) else str(source)
    raw = f"{instrument_id}|{src}|{leg_id or ''}|{key}"
    clean_inst = _SAFE_TOKEN.sub("-", str(instrument_id)).strip("-")[:24]
    clean_key = _SAFE_TOKEN.sub("-", key).strip("-")[:32]
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]
    parts = ["CF", clean_inst, src.upper()[:8], clean_key, digest]
    return CashFlowId("-".join(p for p in parts if p))


def are_economically_equivalent(a: CashFlow, b: CashFlow) -> bool:
    """Return True when two :class:`CashFlow` records represent the exact same economic obligation."""
    if not isinstance(a, CashFlow) or not isinstance(b, CashFlow):
        return False
    return (
        a.instrument_id == b.instrument_id
        and a.cashflow_type == b.cashflow_type
        and a.economic_purpose == b.economic_purpose
        and a.currency == b.currency
        and a.direction == b.direction
        and a.payment_date == b.payment_date
        and a.determination_date == b.determination_date
        and a.accrual_start == b.accrual_start
        and a.accrual_end == b.accrual_end
        and a.payer == b.payer
        and a.receiver == b.receiver
        and a.leg_id == b.leg_id
        and a.obligation_id == b.obligation_id
        and a.status == b.status
        and a.amount.certainty == b.amount.certainty
        and a.amount.value == b.amount.value
        and a.amount.outstanding_inputs == b.amount.outstanding_inputs
    )


def _is_projection(cf: CashFlow) -> bool:
    return cf.amount.certainty in _PROJECTION_CERTAINTIES or cf.status in _PROJECTION_STATUSES


def _is_definitively_resolved(cf: CashFlow) -> bool:
    return cf.amount.certainty in _DEFINITIVE_CERTAINTIES and cf.status not in {
        CashFlowStatus.UNRESOLVED,
        CashFlowStatus.PROJECTED,
        CashFlowStatus.INDICATIVE,
        CashFlowStatus.PROVISIONAL,
        CashFlowStatus.CANCELLED,
        CashFlowStatus.SUPERSEDED,
    }


def _mark_superseded(prior: CashFlow, superseded_by: CashFlowId, reason: str) -> CashFlow:
    new_state = (
        replace(prior.state, record_status=RecordStatus.SUPERSEDED)
        if prior.state is not None
        else CashFlowState(record_status=RecordStatus.SUPERSEDED)
    )
    prior_link = prior.metadata.revision.prior_cashflow_id if prior.metadata.revision else None
    new_meta = replace(
        prior.metadata,
        revision=RevisionLink(
            prior_cashflow_id=prior_link,
            superseded_by_id=superseded_by,
            revision_reason=reason,
        ),
    )
    return replace(
        prior,
        status=CashFlowStatus.SUPERSEDED,
        state=new_state,
        metadata=new_meta,
    )


def _mark_cancelled(prior: CashFlow, reason: str) -> CashFlow:
    new_state = (
        replace(prior.state, obligation_status=ObligationStatus.CANCELLED)
        if prior.state is not None
        else CashFlowState(obligation_status=ObligationStatus.CANCELLED)
    )
    new_meta = replace(
        prior.metadata,
        attributes={**dict(prior.metadata.attributes), "cancellation_reason": reason},
    )
    return replace(
        prior,
        status=CashFlowStatus.CANCELLED,
        state=new_state,
        metadata=new_meta,
    )


def reconcile_incremental_generation(
    candidates: Sequence[CashFlow],
    prior_cashflows: Sequence[CashFlow],
    *,
    cancelled_obligation_ids: frozenset[ObligationId] = frozenset(),
    revised_observations: Sequence[RevisedObservationInput] = (),
    perspective_party: object = None,
) -> tuple[tuple[CashFlow, ...], IncrementalGenerationDiff]:
    """Reconcile candidate generated cashflows against prior cashflows across all six incremental categories.

    Guarantees idempotency: running with identical inputs returns all prior cashflows as ``UNCHANGED``
    with identical IDs and versions, without appending duplicates.
    """
    prior_by_id: dict[CashFlowId, CashFlow] = {cf.cashflow_id: cf for cf in prior_cashflows}
    candidate_by_id: dict[CashFlowId, CashFlow] = {}
    for cf in candidates:
        candidate_by_id[cf.cashflow_id] = cf

    new_obs: list[CashFlow] = []
    resolved_existing: list[CashFlow] = []
    superseded_projs: list[CashFlow] = []
    adjustments: list[CashFlow] = []
    cancellations: list[CashFlow] = []
    unchanged: list[CashFlow] = []
    entries: list[IncrementalDiffEntry] = []

    active_output: dict[CashFlowId, CashFlow] = {}
    handled_prior_ids: set[CashFlowId] = set()

    # 1. Process candidate cashflows against prior cashflows
    for cf_id, cand in candidate_by_id.items():
        if cand.obligation_id is not None and cand.obligation_id in cancelled_obligation_ids:
            # Skip generating new active obligation for an explicitly cancelled obligation
            if cf_id in prior_by_id:
                handled_prior_ids.add(cf_id)
                prior_cf = prior_by_id[cf_id]
                if prior_cf.status is CashFlowStatus.CANCELLED:
                    unchanged.append(prior_cf)
                    entries.append(IncrementalDiffEntry(change_kind=IncrementalChangeKind.UNCHANGED, cashflow=prior_cf, prior_cashflow=prior_cf))
                else:
                    cancelled_cf = _mark_cancelled(prior_cf, "contractual_cancellation")
                    cancellations.append(cancelled_cf)
                    entries.append(
                        IncrementalDiffEntry(
                            change_kind=IncrementalChangeKind.CONTRACTUAL_CANCELLATION,
                            cashflow=cancelled_cf,
                            prior_cashflow=prior_cf,
                            reason="Obligation cancelled",
                        )
                    )
            continue

        if cf_id not in prior_by_id:
            new_obs.append(cand)
            active_output[cf_id] = cand
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.NEW_OBLIGATION,
                    cashflow=cand,
                    reason="New obligation generated",
                )
            )
            continue

        handled_prior_ids.add(cf_id)
        prior_cf = prior_by_id[cf_id]

        if are_economically_equivalent(prior_cf, cand):
            unchanged.append(prior_cf)
            active_output[cf_id] = prior_cf
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.UNCHANGED,
                    cashflow=prior_cf,
                    prior_cashflow=prior_cf,
                )
            )
            continue

        prior_was_projection = _is_projection(prior_cf)
        prior_was_determined = _is_definitively_resolved(prior_cf)
        cand_is_determined = _is_definitively_resolved(cand)

        if not prior_was_determined and cand_is_determined:
            # Previously unresolved or projected obligation is now definitively resolved
            resolved_cf = replace(
                cand,
                version=prior_cf.version + 1,
                metadata=replace(
                    cand.metadata,
                    revision=RevisionLink(
                        prior_cashflow_id=prior_cf.cashflow_id,
                        revision_reason="resolved_existing_obligation",
                    ),
                ),
            )
            resolved_existing.append(resolved_cf)
            active_output[cf_id] = resolved_cf
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.RESOLVED_EXISTING,
                    cashflow=resolved_cf,
                    prior_cashflow=prior_cf,
                    reason="Previously unresolved/projected obligation resolved",
                )
            )
            if prior_was_projection:
                sup = _mark_superseded(prior_cf, resolved_cf.cashflow_id, "superseded_by_resolved_cashflow")
                superseded_projs.append(sup)
                entries.append(
                    IncrementalDiffEntry(
                        change_kind=IncrementalChangeKind.SUPERSEDED_PROJECTION,
                        cashflow=sup,
                        prior_cashflow=prior_cf,
                        reason="Projection superseded by resolved obligation",
                    )
                )
        elif prior_was_projection and not cand_is_determined:
            # Updated projection superseding prior projection
            updated_proj = replace(
                cand,
                version=prior_cf.version + 1,
                metadata=replace(
                    cand.metadata,
                    revision=RevisionLink(
                        prior_cashflow_id=prior_cf.cashflow_id,
                        revision_reason="updated_projection",
                    ),
                ),
            )
            sup = _mark_superseded(prior_cf, updated_proj.cashflow_id, "superseded_by_updated_projection")
            superseded_projs.append(sup)
            active_output[cf_id] = updated_proj
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.SUPERSEDED_PROJECTION,
                    cashflow=sup,
                    prior_cashflow=prior_cf,
                    reason="Projection superseded by updated projection",
                )
            )
        elif prior_was_determined and cand_is_determined:
            # Already-determined cashflow changed -> record adjustment/amended revision
            amended = replace(
                cand,
                version=prior_cf.version + 1,
                state=replace(cand.state, record_status=RecordStatus.AMENDED)
                if cand.state is not None
                else CashFlowState(
                    calculation_status=CalculationStatus.DETERMINED,
                    record_status=RecordStatus.AMENDED,
                ),
                metadata=replace(
                    cand.metadata,
                    revision=RevisionLink(
                        prior_cashflow_id=prior_cf.cashflow_id,
                        revision_reason="adjustment_to_determined_amount",
                    ),
                ),
            )
            adjustments.append(amended)
            active_output[cf_id] = amended
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.ADJUSTMENT_TO_DETERMINED,
                    cashflow=amended,
                    prior_cashflow=prior_cf,
                    reason="Determined cashflow amount amended",
                )
            )
        else:
            # Unresolved metadata/date update
            updated = replace(cand, version=prior_cf.version + 1)
            resolved_existing.append(updated)
            active_output[cf_id] = updated
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.RESOLVED_EXISTING,
                    cashflow=updated,
                    prior_cashflow=prior_cf,
                    reason="Existing obligation updated",
                )
            )

    # 2. Process explicit RevisedObservationInput entries against prior or active determined cashflows
    for rev in revised_observations:
        target = active_output.get(rev.prior_cashflow_id) or prior_by_id.get(rev.prior_cashflow_id)
        if target is None:
            continue
        if target.amount.value is None:
            continue

        delta = rev.revised_amount - target.amount.value
        if delta == Decimal("0"):
            continue

        if rev.handling_mode is RevisionHandlingMode.DELTA_ADJUSTMENT:
            adj_id = stable_cashflow_id(
                target.instrument_id,
                CashFlowGenerationSource.REVISED_OBSERVATION,
                rev.revision_key,
                leg_id=target.leg_id,
            )
            if adj_id in prior_by_id:
                existing_adj = prior_by_id[adj_id]
                handled_prior_ids.add(adj_id)
                unchanged.append(existing_adj)
                active_output[adj_id] = existing_adj
                entries.append(
                    IncrementalDiffEntry(
                        change_kind=IncrementalChangeKind.UNCHANGED,
                        cashflow=existing_adj,
                        prior_cashflow=existing_adj,
                    )
                )
                continue

            if target.payer is not None and target.receiver is not None:
                obl = resolve_signed_obligation(
                    delta,
                    str(target.currency),
                    nominal_payer=target.payer,
                    nominal_receiver=target.receiver,
                )
                persp = perspective_party if perspective_party is not None else target.payer
                adj_dir = obl.direction_for(persp)  # type: ignore[arg-type]
                adj_payer = obl.payer
                adj_receiver = obl.receiver
                adj_mag = obl.magnitude
            else:
                adj_mag = abs(delta)
                adj_dir = target.direction if delta > Decimal("0") else target.direction.reversed()
                adj_payer = target.payer
                adj_receiver = target.receiver

            adj_cf = CashFlow(
                cashflow_id=adj_id,
                instrument_id=target.instrument_id,
                cashflow_type=rev.adjustment_cashflow_type,
                economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
                amount=KnownAmount(value=adj_mag, currency=target.currency),
                currency=target.currency,
                direction=adj_dir,
                payment_date=rev.payment_date or target.payment_date,
                payer=adj_payer,
                receiver=adj_receiver,
                leg_id=target.leg_id,
                obligation_id=target.obligation_id,
                status=CashFlowStatus.CONFIRMED,
                state=CashFlowState(
                    calculation_status=CalculationStatus.DETERMINED,
                    record_status=RecordStatus.ORIGINAL,
                ),
                metadata=replace(
                    target.metadata,
                    revision=RevisionLink(
                        prior_cashflow_id=target.cashflow_id,
                        revision_reason=rev.revision_reason,
                    ),
                    attributes={
                        **dict(target.metadata.attributes),
                        **dict(rev.attributes),
                        "observation_reference": rev.observation_reference,
                        "prior_amount": str(target.amount.value),
                        "revised_amount": str(rev.revised_amount),
                        "signed_delta": str(delta),
                    },
                ),
            )
            adjustments.append(adj_cf)
            active_output[adj_id] = adj_cf
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.ADJUSTMENT_TO_DETERMINED,
                    cashflow=adj_cf,
                    prior_cashflow=target,
                    reason=rev.revision_reason,
                )
            )
        else:
            # SUPERSEDE_AND_REPLACE
            rep_id = stable_cashflow_id(
                target.instrument_id,
                CashFlowGenerationSource.REVISED_OBSERVATION,
                f"{rev.revision_key}-replacement",
                leg_id=target.leg_id,
            )
            if rep_id in prior_by_id:
                existing_rep = prior_by_id[rep_id]
                handled_prior_ids.add(rep_id)
                unchanged.append(existing_rep)
                active_output[rep_id] = existing_rep
                entries.append(
                    IncrementalDiffEntry(
                        change_kind=IncrementalChangeKind.UNCHANGED,
                        cashflow=existing_rep,
                        prior_cashflow=existing_rep,
                    )
                )
                continue

            sup = _mark_superseded(target, rep_id, rev.revision_reason)
            superseded_projs.append(sup)
            active_output.pop(target.cashflow_id, None)
            rep_amt = (
                ZeroAmount(currency=target.currency)
                if rev.revised_amount == Decimal("0")
                else KnownAmount(value=abs(rev.revised_amount), currency=target.currency)
            )
            rep_cf = replace(
                target,
                cashflow_id=rep_id,
                version=target.version + 1,
                amount=rep_amt,
                payment_date=rev.payment_date or target.payment_date,
                status=CashFlowStatus.CONFIRMED,
                state=CashFlowState(
                    calculation_status=CalculationStatus.DETERMINED,
                    record_status=RecordStatus.AMENDED,
                ),
                metadata=replace(
                    target.metadata,
                    revision=RevisionLink(
                        prior_cashflow_id=target.cashflow_id,
                        revision_reason=rev.revision_reason,
                    ),
                    attributes={
                        **dict(target.metadata.attributes),
                        **dict(rev.attributes),
                        "observation_reference": rev.observation_reference,
                    },
                ),
            )
            adjustments.append(rep_cf)
            active_output[rep_id] = rep_cf
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.SUPERSEDED_PROJECTION,
                    cashflow=sup,
                    prior_cashflow=target,
                    reason=rev.revision_reason,
                )
            )
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.ADJUSTMENT_TO_DETERMINED,
                    cashflow=rep_cf,
                    prior_cashflow=target,
                    reason=rev.revision_reason,
                )
            )

    # 3. Handle prior cashflows not re-emitted in candidates (cancellations or retained prior records)
    for cf_id, prior_cf in prior_by_id.items():
        if cf_id in handled_prior_ids:
            continue
        if prior_cf.obligation_id is not None and prior_cf.obligation_id in cancelled_obligation_ids:
            if prior_cf.status is CashFlowStatus.CANCELLED:
                unchanged.append(prior_cf)
                entries.append(
                    IncrementalDiffEntry(
                        change_kind=IncrementalChangeKind.UNCHANGED,
                        cashflow=prior_cf,
                        prior_cashflow=prior_cf,
                    )
                )
            else:
                cancelled_cf = _mark_cancelled(prior_cf, "contractual_cancellation")
                cancellations.append(cancelled_cf)
                entries.append(
                    IncrementalDiffEntry(
                        change_kind=IncrementalChangeKind.CONTRACTUAL_CANCELLATION,
                        cashflow=cancelled_cf,
                        prior_cashflow=prior_cf,
                        reason="Prior obligation cancelled",
                    )
                )
        elif prior_cf.status not in {CashFlowStatus.SUPERSEDED, CashFlowStatus.CANCELLED}:
            # Preserve previously established cashflows not re-emitted (never drop settled/determined history)
            unchanged.append(prior_cf)
            active_output[cf_id] = prior_cf
            entries.append(
                IncrementalDiffEntry(
                    change_kind=IncrementalChangeKind.UNCHANGED,
                    cashflow=prior_cf,
                    prior_cashflow=prior_cf,
                )
            )

    diff = IncrementalGenerationDiff(
        new_obligations=tuple(new_obs),
        resolved_existing=tuple(resolved_existing),
        superseded_projections=tuple(superseded_projs),
        adjustments=tuple(adjustments),
        cancellations=tuple(cancellations),
        unchanged=tuple(unchanged),
        entries=tuple(entries),
    )
    return tuple(active_output.values()), diff

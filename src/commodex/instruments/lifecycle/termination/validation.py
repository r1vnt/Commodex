"""Validate each transition against preceding evidence, including restored histories."""

from dataclasses import dataclass
from decimal import Decimal, Inexact, localcontext

from ..types import _compare_same_precision
from ..obligations.types import ObligationState, SettlementObligation
from ..obligations.outstanding import get_obligations
from .types import (
    Obligation, TerminationEventKind as Kind, TerminationRecord, TerminationState,
    TerminationStatus as Status,
)


@dataclass(frozen=True, slots=True)
class _Progress:
    status: Status
    remaining_fraction: Decimal
    obligations: tuple[Obligation, ...]


def _replay(state: TerminationState) -> _Progress:
    if not isinstance(state, TerminationState):
        raise TypeError("Expected TerminationState")
    status = Status.ACTIVE
    remaining = Decimal(1)
    outstanding = {}
    known_ids = set()
    records = set()
    last = None
    closed_out = False

    def add(obligation):
        if not isinstance(obligation, Obligation):
            raise TypeError("Expected a Core cash or physical obligation")
        if obligation.contract_id != state.contract_id:
            raise ValueError("Obligation belongs to another contract")
        if obligation.obligation_id in known_ids:
            raise ValueError("Duplicate obligation ID")
        known_ids.add(obligation.obligation_id)
        outstanding[obligation.obligation_id] = obligation

    for obligation in state.obligations:
        add(obligation)
    links = state.linked_obligations
    if links is not None:
        if not isinstance(links, ObligationState) or links.instrument_id != state.instrument_id:
            raise ValueError("Expected obligation links for this instrument")
        for link in links:
            if isinstance(link.obligation, SettlementObligation) and link.obligation.contract_id != state.contract_id:
                raise ValueError("Linked obligation belongs to another contract")
    for record in state.records:
        if not isinstance(record, TerminationRecord):
            raise TypeError("Expected TerminationRecord")
        if record.record_id in records:
            raise ValueError("Duplicate termination record ID")
        records.add(record.record_id)
        if last is not None and _compare_same_precision(record.occurred_at, last, label="termination") < 0:
            raise ValueError("Termination evidence must be chronological")
        last = record.occurred_at
        kind = record.kind
        if status == Status.ARCHIVED or (status == Status.COMPLETED and kind != Kind.ARCHIVAL):
            raise ValueError("Cannot change a completed or archived contract")
        if kind not in (Kind.NATURAL, Kind.COMPLETION, Kind.ARCHIVAL) and not record.evidence_reference:
            raise ValueError(f"{kind.value} requires explicit evidence")
        if (kind == Kind.PARTIAL) != (record.fraction is not None):
            raise ValueError("Fraction applies only to partial termination")
        if (kind == Kind.REPLACEMENT) != (record.replacement_contract_id is not None):
            raise ValueError("Replacement requires a successor contract")
        if record.replacement_contract_id == state.contract_id:
            raise ValueError("A contract cannot replace itself")
        if record.obligation_ids and kind not in (Kind.DISCHARGE, Kind.CLOSE_OUT):
            raise ValueError("Only discharge or explicit close-out can retire obligations")
        if record.crystallised_obligations and kind != Kind.CLOSE_OUT:
            raise ValueError("Only close-out can crystallise obligations")
        if kind == Kind.ARCHIVAL:
            if status != Status.COMPLETED:
                raise ValueError("Archival requires completion")
            status = Status.ARCHIVED
        elif kind == Kind.COMPLETION:
            if links is not None:
                visible = get_obligations(links, as_of=last)
                if len(visible) != len(links.obligations) or any(not o.status.resolved for o in visible):
                    raise ValueError("Unresolved linked obligations at completion")
                for link in visible:
                    if outstanding.get(link.obligation_id) == link.obligation:
                        del outstanding[link.obligation_id]
            if status != Status.TERMINATED or outstanding:
                raise ValueError("Completion requires termination and no residual obligations")
            status = Status.COMPLETED
        elif kind in (Kind.CLOSE_OUT, Kind.DISCHARGE):
            if kind == Kind.DISCHARGE:
                if status not in (Status.PARTIALLY_TERMINATED, Status.TERMINATED) or not record.obligation_ids:
                    raise ValueError("Expected residual obligations after termination")
            else:
                if closed_out:
                    raise ValueError("Close-out already recorded")
                closed_out = True
                status, remaining = Status.TERMINATED, Decimal(0)
            for oid in record.obligation_ids:
                if oid not in outstanding:
                    raise KeyError(f"Unknown or already discharged obligation {oid!r}")
                del outstanding[oid]
            for obligation in record.crystallised_obligations:
                add(obligation)
        elif status == Status.TERMINATED:
            raise ValueError("Contract already terminated")
        elif kind == Kind.PARTIAL:
            if record.fraction >= remaining:
                raise ValueError("Partial termination must leave an active remainder")
            with localcontext() as context:
                context.traps[Inexact] = True
                remaining -= record.fraction
            status = Status.PARTIALLY_TERMINATED
        else:
            if kind == Kind.NATURAL:
                if state.contractual_end is None or _compare_same_precision(
                    last, state.contractual_end, label="contractual end"
                ) < 0:
                    raise ValueError("Natural termination requires reaching the contractual end")
            status, remaining = Status.TERMINATED, Decimal(0)
    return _Progress(status, remaining, tuple(outstanding.values()))


def validate_termination_state(state: TerminationState) -> None:
    _replay(state)

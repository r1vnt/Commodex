"""Revision resolution engine supporting all seven Section 37.1 policies."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from .revision_chain import RevisionChain, get_revision_chain
from .types import (
    ContractualRevisionPolicy,
    RevisionRecord,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "RevisionResolutionRule",
    "RevisionResolutionResult",
    "resolve_revision",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionResolutionRule:
    """Policy specification governing revision selection (Section 37.1)."""

    policy: ContractualRevisionPolicy | str
    pinned_observation_id: str | None = None
    pinned_revision_number: int | None = None
    contractual_cutoff: datetime | None = None
    settlement_already_determined: bool = False
    settled_observation_id: str | None = None

    def __post_init__(self) -> None:
        pol = (
            self.policy
            if isinstance(self.policy, ContractualRevisionPolicy)
            else ContractualRevisionPolicy(str(self.policy))
        )
        object.__setattr__(self, "policy", pol)
        object.__setattr__(self, "pinned_observation_id", _opt_text(self.pinned_observation_id, "pinned_observation_id"))
        if self.pinned_revision_number is not None:
            if (
                isinstance(self.pinned_revision_number, bool)
                or not isinstance(self.pinned_revision_number, int)
                or self.pinned_revision_number < 0
            ):
                raise ValueError("pinned_revision_number must be a non-negative integer")
        object.__setattr__(self, "contractual_cutoff", _opt_utc(self.contractual_cutoff, "contractual_cutoff"))
        if not isinstance(self.settlement_already_determined, bool):
            raise TypeError("settlement_already_determined must be a bool")
        object.__setattr__(
            self,
            "settled_observation_id",
            _opt_text(self.settled_observation_id, "settled_observation_id"),
        )

        if pol is ContractualRevisionPolicy.PINNED_REVISION and (
            self.pinned_observation_id is None and self.pinned_revision_number is None
        ):
            raise ValueError("PINNED_REVISION requires pinned_observation_id or pinned_revision_number")
        if pol is ContractualRevisionPolicy.CONTRACTUAL_CUTOFF and self.contractual_cutoff is None:
            raise ValueError("CONTRACTUAL_CUTOFF requires contractual_cutoff timestamp")


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionResolutionResult:
    """Audit-ready revision selection outcome.

    Observables never automatically modifies settled contracts: even under
    ``REOPEN_SETTLEMENT``, ``mutated_settled_contract`` is always ``False`` while
    ``reopen_settlement_signal`` communicates that Lifecycle/Settlement should
    evaluate whether to reopen an already determined obligation.
    """

    selected_record: RevisionRecord | None
    original_record: RevisionRecord | None
    latest_eligible_record: RevisionRecord | None
    policy: ContractualRevisionPolicy
    as_of: datetime | None
    ignored_late_revisions: tuple[RevisionRecord, ...] = ()
    reopen_settlement_signal: bool = False
    mutated_settled_contract: bool = False
    reason: str


def _latest_non_withdrawn(records: Sequence[RevisionRecord]) -> RevisionRecord | None:
    if not records:
        return None
    latest = max(records, key=lambda r: (r.revision_number, r.knowledge_time, r.published_at))
    return None if latest.is_withdrawal else latest


def resolve_revision(
    chain_or_records: RevisionChain | Sequence[RevisionRecord],
    *,
    rule: RevisionResolutionRule | ContractualRevisionPolicy | str,
    as_of: datetime | UTCTimestamp | None = None,
) -> RevisionResolutionResult:
    """Resolve the applicable revision according to ``rule`` and optional ``as_of`` (Section 37.2)."""
    res_rule = (
        rule
        if isinstance(rule, RevisionResolutionRule)
        else RevisionResolutionRule(policy=rule)
    )
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None

    if isinstance(chain_or_records, RevisionChain):
        chain = chain_or_records.as_of(eval_ts) if eval_ts is not None else chain_or_records
    else:
        seq = tuple(chain_or_records)
        if not seq:
            return RevisionResolutionResult(
                selected_record=None,
                original_record=None,
                latest_eligible_record=None,
                policy=res_rule.policy,
                as_of=eval_ts,
                reason="No revisions available",
            )
        chain = get_revision_chain(seq, as_of=eval_ts)

    recs = chain.records
    orig = chain.original
    latest_active = _latest_non_withdrawn(recs)
    pol = res_rule.policy

    if not recs:
        return RevisionResolutionResult(
            selected_record=None,
            original_record=None,
            latest_eligible_record=None,
            policy=pol,
            as_of=eval_ts,
            reason="No revisions known as of evaluation time",
        )

    if pol is ContractualRevisionPolicy.FIRST_PUBLISHED:
        non_withdrawn = [r for r in recs if not r.is_withdrawal]
        selected = min(non_withdrawn, key=lambda r: (r.revision_number, r.published_at)) if non_withdrawn else None
        return RevisionResolutionResult(
            selected_record=selected,
            original_record=orig,
            latest_eligible_record=latest_active,
            policy=pol,
            as_of=eval_ts,
            reason="Selected first published eligible observation",
        )

    if pol is ContractualRevisionPolicy.LATEST_AVAILABLE:
        return RevisionResolutionResult(
            selected_record=latest_active,
            original_record=orig,
            latest_eligible_record=latest_active,
            policy=pol,
            as_of=eval_ts,
            reason=(
                "Selected latest available non-withdrawn revision"
                if latest_active is not None
                else "Latest revision is withdrawn"
            ),
        )

    if pol is ContractualRevisionPolicy.FINAL_ONLY:
        finals = [r for r in recs if r.is_final_class]
        # Respect active withdrawal if the very latest record withdrew the final value
        if recs[-1].is_withdrawal:
            selected = None
            why = "Latest observation was withdrawn; no active FINAL revision"
        else:
            selected = max(finals, key=lambda r: (r.revision_number, r.knowledge_time)) if finals else None
            why = "Selected latest FINAL/CORRECTED revision" if selected is not None else "No FINAL revision available"
        return RevisionResolutionResult(
            selected_record=selected,
            original_record=orig,
            latest_eligible_record=selected,
            policy=pol,
            as_of=eval_ts,
            reason=why,
        )

    if pol is ContractualRevisionPolicy.PINNED_REVISION:
        selected = None
        if res_rule.pinned_observation_id is not None:
            selected = chain.get_by_id(res_rule.pinned_observation_id)
        elif res_rule.pinned_revision_number is not None:
            selected = chain.get_by_revision_number(res_rule.pinned_revision_number)
        return RevisionResolutionResult(
            selected_record=selected,
            original_record=orig,
            latest_eligible_record=latest_active,
            policy=pol,
            as_of=eval_ts,
            reason="Selected explicitly pinned revision" if selected is not None else "Pinned revision not known as of evaluation time",
        )

    if pol is ContractualRevisionPolicy.CONTRACTUAL_CUTOFF:
        assert res_rule.contractual_cutoff is not None
        before_cutoff = [r for r in recs if r.knowledge_time <= res_rule.contractual_cutoff]
        after_cutoff = tuple(r for r in recs if r.knowledge_time > res_rule.contractual_cutoff)
        selected = _latest_non_withdrawn(before_cutoff)
        return RevisionResolutionResult(
            selected_record=selected,
            original_record=orig,
            latest_eligible_record=latest_active,
            policy=pol,
            as_of=eval_ts,
            ignored_late_revisions=after_cutoff,
            reason="Selected latest revision published on or before contractual cutoff",
        )

    if pol is ContractualRevisionPolicy.IGNORE_LATE_CORRECTION:
        if res_rule.contractual_cutoff is not None:
            before_cutoff = [r for r in recs if r.knowledge_time <= res_rule.contractual_cutoff]
            after_cutoff = tuple(r for r in recs if r.knowledge_time > res_rule.contractual_cutoff)
            selected = _latest_non_withdrawn(before_cutoff)
        elif res_rule.settlement_already_determined:
            if res_rule.settled_observation_id is not None:
                selected = chain.get_by_id(res_rule.settled_observation_id)
            else:
                selected = orig if (orig is not None and not orig.is_withdrawal) else None
            after_cutoff = tuple(
                r for r in recs if selected is None or r.revision_number > selected.revision_number
            )
        else:
            selected = latest_active
            after_cutoff = ()
        return RevisionResolutionResult(
            selected_record=selected,
            original_record=orig,
            latest_eligible_record=latest_active,
            policy=pol,
            as_of=eval_ts,
            ignored_late_revisions=after_cutoff,
            reopen_settlement_signal=False,
            mutated_settled_contract=False,
            reason="Retained pre-cutoff / settled contractual value and ignored late corrections",
        )

    # ContractualRevisionPolicy.REOPEN_SETTLEMENT
    # Exposes the latest eligible revised value AND signals reopen_settlement_signal=True
    # when a settled obligation is superseded, without mutating settled contracts automatically.
    prior_id = res_rule.settled_observation_id or (orig.observation_id if orig is not None else None)
    reopen = bool(
        res_rule.settlement_already_determined
        and latest_active is not None
        and prior_id is not None
        and latest_active.observation_id != prior_id
    )
    return RevisionResolutionResult(
        selected_record=latest_active,
        original_record=orig,
        latest_eligible_record=latest_active,
        policy=pol,
        as_of=eval_ts,
        reopen_settlement_signal=reopen,
        mutated_settled_contract=False,
        reason=(
            "Exposed eligible revised value with reopen_settlement_signal=True for Lifecycle/Settlement"
            if reopen
            else "Exposed eligible latest value under REOPEN_SETTLEMENT policy"
        ),
    )

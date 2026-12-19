"""Observation comparison and downstream requirement impact analysis (Section 37.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .revision_chain import RevisionChain
from .revision_policy import RevisionResolutionRule, resolve_revision
from .types import RevisionRecord, _opt_text, _req_utc

__all__ = (
    "ObservationComparison",
    "RequirementBinding",
    "AffectedRequirement",
    "compare_observations",
    "get_affected_requirements",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationComparison:
    """Structured difference between two revisions of an observation."""

    earlier_id: str
    later_id: str
    earlier_value: Decimal | None
    later_value: Decimal | None
    value_delta: Decimal | None
    relative_change: Decimal | None
    status_changed: bool
    unit_changed: bool
    currency_changed: bool
    publication_time_delta: timedelta
    earlier_run: str | None
    later_run: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class RequirementBinding:
    """Declarative binding of a downstream contractual requirement to an observable slot and policy."""

    requirement_id: str
    instrument_reference: str
    observable_reference: str
    series_key: str
    resolution_rule: RevisionResolutionRule
    contract_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "instrument_reference", _text(self.instrument_reference, "instrument_reference"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "series_key", _text(self.series_key, "series_key"))
        if not isinstance(self.resolution_rule, RevisionResolutionRule):
            raise TypeError("resolution_rule must be a RevisionResolutionRule")
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class AffectedRequirement:
    """Impact record identifying a downstream requirement whose resolved observation changed."""

    requirement_id: str
    instrument_reference: str
    prior_observation_id: str | None
    new_observation_id: str | None
    value_delta: Decimal | None
    requires_reassessment: bool
    reopen_settlement_signal: bool
    mutated_settled_contract: bool = False
    reason: str


def compare_observations(earlier: RevisionRecord, later: RevisionRecord) -> ObservationComparison:
    """Compare two :class:`RevisionRecord` objects and compute exact deltas (Section 37.2)."""
    if not isinstance(earlier, RevisionRecord) or not isinstance(later, RevisionRecord):
        raise TypeError("earlier and later must be RevisionRecord instances")

    delta: Decimal | None = None
    rel: Decimal | None = None
    if earlier.value is not None and later.value is not None and earlier.unit == later.unit and earlier.currency == later.currency:
        delta = later.value - earlier.value
        if earlier.value != _ZERO:
            rel = delta / earlier.value

    return ObservationComparison(
        earlier_id=earlier.observation_id,
        later_id=later.observation_id,
        earlier_value=earlier.value,
        later_value=later.value,
        value_delta=delta,
        relative_change=rel,
        status_changed=earlier.status != later.status,
        unit_changed=earlier.unit != later.unit,
        currency_changed=earlier.currency != later.currency,
        publication_time_delta=later.published_at - earlier.published_at,
        earlier_run=earlier.settlement_run,
        later_run=later.settlement_run,
    )


def get_affected_requirements(
    bindings: Sequence[RequirementBinding],
    *,
    before_chain: RevisionChain,
    after_chain: RevisionChain,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[AffectedRequirement, ...]:
    """Identify every downstream requirement affected by revisions between ``before_chain`` and ``after_chain`` (Section 37.2).

    Evaluates each binding's contractual revision policy without mutating any
    settled contract.
    """
    if not isinstance(before_chain, RevisionChain) or not isinstance(after_chain, RevisionChain):
        raise TypeError("before_chain and after_chain must be RevisionChain instances")
    eval_ts = _req_utc(as_of, "as_of") if as_of is not None else None

    affected: list[AffectedRequirement] = []
    for binding in bindings:
        if not isinstance(binding, RequirementBinding):
            raise TypeError("All bindings must be RequirementBinding instances")
        if (
            binding.observable_reference != after_chain.observable_reference
            or binding.series_key != after_chain.series_key
        ):
            continue

        res_before = resolve_revision(before_chain, rule=binding.resolution_rule, as_of=eval_ts)
        res_after = resolve_revision(after_chain, rule=binding.resolution_rule, as_of=eval_ts)

        prior_rec = res_before.selected_record
        new_rec = res_after.selected_record
        prior_id = prior_rec.observation_id if prior_rec is not None else None
        new_id = new_rec.observation_id if new_rec is not None else None

        if prior_id != new_id:
            delta: Decimal | None = None
            if (
                prior_rec is not None
                and new_rec is not None
                and prior_rec.value is not None
                and new_rec.value is not None
            ):
                delta = new_rec.value - prior_rec.value
            affected.append(
                AffectedRequirement(
                    requirement_id=binding.requirement_id,
                    instrument_reference=binding.instrument_reference,
                    prior_observation_id=prior_id,
                    new_observation_id=new_id,
                    value_delta=delta,
                    requires_reassessment=True,
                    reopen_settlement_signal=res_after.reopen_settlement_signal,
                    mutated_settled_contract=False,
                    reason=(
                        f"Selected observation changed from {prior_id!r} to {new_id!r} "
                        f"under policy {binding.resolution_rule.policy.value}"
                    ),
                )
            )

    return tuple(affected)

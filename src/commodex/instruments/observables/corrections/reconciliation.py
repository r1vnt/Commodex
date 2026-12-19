"""Multi-run settlement and metering revision reconciliation (e.g. Elexon BSC II -> SF -> R1 -> R2 -> R3 -> RF) (Section 37)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .revision_chain import RevisionChain
from .types import RevisionRecord

__all__ = (
    "RunStepDelta",
    "RevisionReconciliationReport",
    "reconcile_revision_runs",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunStepDelta:
    """Single reconciliation step between consecutive settlement or metering runs."""

    from_observation_id: str
    to_observation_id: str
    from_run: str | None
    to_run: str | None
    from_value: Decimal | None
    to_value: Decimal | None
    step_delta: Decimal | None


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionReconciliationReport:
    """Cumulative and step-by-step reconciliation across revision runs."""

    observable_reference: str
    series_key: str
    baseline_record: RevisionRecord | None
    target_record: RevisionRecord | None
    run_sequence: tuple[str | None, ...]
    step_deltas: tuple[RunStepDelta, ...]
    cumulative_delta: Decimal | None
    has_net_change: bool


def reconcile_revision_runs(
    chain: RevisionChain,
    *,
    baseline_run: str | None = None,
    target_run: str | None = None,
) -> RevisionReconciliationReport:
    """Reconcile cumulative and incremental adjustments across settlement/metering runs in ``chain``."""
    if not isinstance(chain, RevisionChain):
        raise TypeError("chain must be a RevisionChain")

    active_recs = tuple(r for r in chain.records if not r.is_withdrawal)
    if not active_recs:
        return RevisionReconciliationReport(
            observable_reference=chain.observable_reference,
            series_key=chain.series_key,
            baseline_record=None,
            target_record=None,
            run_sequence=(),
            step_deltas=(),
            cumulative_delta=None,
            has_net_change=False,
        )

    baseline = (
        chain.get_by_settlement_run(baseline_run) if baseline_run is not None else active_recs[0]
    )
    target = (
        chain.get_by_settlement_run(target_run) if target_run is not None else active_recs[-1]
    )
    if baseline is None:
        raise ValueError(f"Baseline settlement_run {baseline_run!r} not found in revision chain")
    if target is None:
        raise ValueError(f"Target settlement_run {target_run!r} not found in revision chain")

    window = [
        r
        for r in active_recs
        if baseline.revision_number <= r.revision_number <= target.revision_number
    ]
    steps: list[RunStepDelta] = []
    for prev, curr in zip(window, window[1:]):
        delta = (
            curr.value - prev.value
            if (prev.value is not None and curr.value is not None and prev.unit == curr.unit and prev.currency == curr.currency)
            else None
        )
        steps.append(
            RunStepDelta(
                from_observation_id=prev.observation_id,
                to_observation_id=curr.observation_id,
                from_run=prev.settlement_run,
                to_run=curr.settlement_run,
                from_value=prev.value,
                to_value=curr.value,
                step_delta=delta,
            )
        )

    cum_delta = (
        target.value - baseline.value
        if (
            baseline.value is not None
            and target.value is not None
            and baseline.unit == target.unit
            and baseline.currency == target.currency
        )
        else None
    )

    return RevisionReconciliationReport(
        observable_reference=chain.observable_reference,
        series_key=chain.series_key,
        baseline_record=baseline,
        target_record=target,
        run_sequence=tuple(r.settlement_run for r in window),
        step_deltas=tuple(steps),
        cumulative_delta=cum_delta,
        has_net_change=cum_delta is not None and cum_delta != Decimal("0"),
    )

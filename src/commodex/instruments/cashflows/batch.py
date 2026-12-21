"""Batch cashflow generation across multiple instruments and contractual legs with error isolation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..base.protocols import InstrumentProtocol
from .base import CashFlow
from .collections import CashFlowCollection
from .generation.engine import CashFlowGenerationEngine
from .generation.result import CashFlowGenerationResult
from .identifiers import InstrumentId, LegId
from .protocols import CashFlowGenerator

__all__ = (
    "InstrumentBatchItem",
    "InstrumentBatchOutcome",
    "BatchGenerationResult",
    "generate_cashflows_batch",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentBatchItem:
    """Single instrument + context + optional leg filter submitted to batch cashflow generation."""

    instrument: InstrumentProtocol
    context: Any
    leg_ids: tuple[LegId, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "leg_ids",
            tuple(lid if isinstance(lid, LegId) else LegId(str(lid)) for lid in self.leg_ids),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentBatchOutcome:
    """Per-instrument outcome from a batch generation run."""

    instrument_id: InstrumentId
    succeeded: bool
    result: CashFlowGenerationResult | None = None
    filtered_cashflows: tuple[CashFlow, ...] = ()
    error: str | None = None


@dataclass(frozen=True, kw_only=True)
class BatchGenerationResult:
    """Aggregated outcome of generating cashflows across a portfolio of instruments and legs."""

    outcomes: tuple[InstrumentBatchOutcome, ...]
    combined_cashflows: CashFlowCollection
    failed_instrument_ids: tuple[InstrumentId, ...]

    @property
    def total_instruments(self) -> int:
        return len(self.outcomes)

    @property
    def succeeded_count(self) -> int:
        return sum(1 for o in self.outcomes if o.succeeded)

    @property
    def failed_count(self) -> int:
        return len(self.failed_instrument_ids)


def generate_cashflows_batch(
    items: Sequence[InstrumentBatchItem],
    *,
    generator: CashFlowGenerator | None = None,
    continue_on_error: bool = True,
) -> BatchGenerationResult:
    """Generate cashflows across multiple instruments and optional contractual leg filters."""
    gen: CashFlowGenerator = generator if generator is not None else CashFlowGenerationEngine()
    if not isinstance(gen, CashFlowGenerator):
        raise TypeError(f"Expected CashFlowGenerator, got {type(gen).__name__}")

    outcomes: list[InstrumentBatchOutcome] = []
    all_cfs: list[CashFlow] = []
    failed_ids: list[InstrumentId] = []

    for item in items:
        if not isinstance(item, InstrumentBatchItem):
            raise TypeError(f"Expected InstrumentBatchItem, got {type(item).__name__}")
        iid = InstrumentId(str(item.instrument.instrument_id))
        try:
            res = gen.generate(item.instrument, item.context)
            cfs = res.all_active_cashflows
            if item.leg_ids:
                allowed = set(item.leg_ids)
                cfs = tuple(cf for cf in cfs if cf.leg_id in allowed)
            all_cfs.extend(cfs)
            outcomes.append(
                InstrumentBatchOutcome(
                    instrument_id=iid,
                    succeeded=True,
                    result=res,
                    filtered_cashflows=cfs,
                )
            )
        except Exception as exc:
            if not continue_on_error:
                raise
            failed_ids.append(iid)
            outcomes.append(
                InstrumentBatchOutcome(
                    instrument_id=iid,
                    succeeded=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )

    return BatchGenerationResult(
        outcomes=tuple(outcomes),
        combined_cashflows=CashFlowCollection.of(all_cfs),
        failed_instrument_ids=tuple(failed_ids),
    )

"""Transaction-based benchmark assessment constructors (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import AssessmentDiscoveryBasis
from .types import BenchmarkObservation

__all__ = (
    "TransactionEvidence",
    "create_transaction_based_assessment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TransactionEvidence:
    """Summary evidence for a transaction-based benchmark assessment."""

    transaction_count: int
    total_volume: Decimal | None = None
    volume_unit: str | None = None
    vwap: Decimal | None = None

    def __post_init__(self) -> None:
        if isinstance(self.transaction_count, bool) or not isinstance(self.transaction_count, int):
            raise TypeError("transaction_count must be an int")
        if self.transaction_count < 0:
            raise ValueError("transaction_count must be non-negative")
        if self.total_volume is not None:
            if isinstance(self.total_volume, (bool, float)):
                raise TypeError("total_volume must be Decimal, int, or decimal string")
            vol = self.total_volume if isinstance(self.total_volume, Decimal) else Decimal(str(self.total_volume))
            if not vol.is_finite() or vol < 0:
                raise ValueError("total_volume must be finite and non-negative")
            object.__setattr__(self, "total_volume", vol)
        if self.vwap is not None:
            if isinstance(self.vwap, (bool, float)):
                raise TypeError("vwap must be Decimal, int, or decimal string")
            vw = self.vwap if isinstance(self.vwap, Decimal) else Decimal(str(self.vwap))
            if not vw.is_finite():
                raise ValueError("vwap must be finite")
            object.__setattr__(self, "vwap", vw)


def create_transaction_based_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    evidence: TransactionEvidence,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a transaction-based :class:`BenchmarkObservation` carrying verifiable trade-count/volume metadata."""
    if not isinstance(evidence, TransactionEvidence):
        raise TypeError("evidence must be a TransactionEvidence instance")
    merged_meta = dict(metadata or {})
    merged_meta["transaction_count"] = evidence.transaction_count
    if evidence.total_volume is not None:
        merged_meta["total_volume"] = str(evidence.total_volume)
    if evidence.volume_unit is not None:
        merged_meta["volume_unit"] = evidence.volume_unit
    if evidence.vwap is not None:
        merged_meta["vwap"] = str(evidence.vwap)
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        discovery_basis=AssessmentDiscoveryBasis.TRANSACTION_BASED,
        metadata=merged_meta,
        **kwargs,
    )

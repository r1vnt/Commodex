"""Price selection and benchmark publication policies for a settlement route."""

from dataclasses import dataclass

from ....core.conventions.benchmarks import (
    BenchmarkCorrectionPolicy, BenchmarkFallbackPolicy, CorrectionTreatment,
)
from ....core.conventions.settlement import AveragingConvention, SettlementPriceRule


@dataclass(frozen=True, slots=True)
class SettlementReferenceSpecification:
    price_rule: SettlementPriceRule
    averaging: AveragingConvention | None = None
    correction_policy: BenchmarkCorrectionPolicy | None = None
    fallback_policy: BenchmarkFallbackPolicy | None = None

    def __post_init__(self):
        if not isinstance(self.price_rule, SettlementPriceRule):
            raise TypeError("Expected SettlementPriceRule")
        for value, kind in ((self.averaging, AveragingConvention),
                            (self.correction_policy, BenchmarkCorrectionPolicy),
                            (self.fallback_policy, BenchmarkFallbackPolicy)):
            if value is not None and not isinstance(value, kind):
                raise TypeError(f"Expected {kind.__name__}")
        if self.averaging:
            for field in ("benchmark_id", "currency", "price_unit"):
                price = getattr(self.price_rule, field)
                average = getattr(self.averaging, field)
                if price and average and price != average:
                    raise ValueError(f"Conflicting settlement and averaging {field}")
        if (self.correction_policy or self.fallback_policy) and not self.benchmark_id:
            raise ValueError("Benchmark policies require a benchmark reference")

    @property
    def benchmark_id(self) -> str | None:
        return self.price_rule.benchmark_id or (self.averaging and self.averaging.benchmark_id)

    @property
    def permits_adjustment(self) -> bool:
        policy = self.correction_policy
        return policy is not None and (
            policy.generates_true_up or policy.treatment == CorrectionTreatment.TRUE_UP_ADJUSTMENT
        )

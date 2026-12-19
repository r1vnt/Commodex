"""Batch controls shared with the scalar evaluator."""
from dataclasses import dataclass
from ..evaluation import EvaluationErrorPolicy, EvaluationOptions
from .validation import positive_size


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchOptions:
    chunk_size: int = 256
    workers: int = 1
    evaluation: EvaluationOptions = EvaluationOptions(enable_tracing=False)

    def __post_init__(self):
        positive_size(self.chunk_size, "chunk_size")
        positive_size(self.workers, "workers")
        if not isinstance(self.evaluation, EvaluationOptions):
            raise TypeError("Expected EvaluationOptions")


BatchFailurePolicy = EvaluationErrorPolicy

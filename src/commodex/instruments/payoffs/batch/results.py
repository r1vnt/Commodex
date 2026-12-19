from dataclasses import dataclass
from ..evaluation import EvaluationErrorRecord, EvaluationOutcome


@dataclass(frozen=True, slots=True)
class BatchItem:
    request_id: str
    outcome: EvaluationOutcome | None
    error: EvaluationErrorRecord | None

    @property
    def succeeded(self):
        return self.outcome is not None and self.error is None


@dataclass(frozen=True, slots=True)
class BatchResult:
    items: tuple[BatchItem, ...]

    @property
    def errors(self):
        return tuple(item.error for item in self.items if item.error is not None)

    @property
    def success_count(self):
        return sum(item.succeeded for item in self.items)

    @property
    def failure_count(self):
        return len(self.items) - self.success_count

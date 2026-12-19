"""Independent scalar payoff requests with ordered streaming and optional threads."""
from .chunking import iter_chunks
from .evaluator import evaluate_batch, iter_batch
from .grouping import group_requests
from .requests import PayoffRequest
from .results import BatchItem, BatchResult
from .types import BatchFailurePolicy, BatchOptions
from ..evaluation import EvaluationOptions

__all__ = ("BatchFailurePolicy", "BatchOptions", "EvaluationOptions", "PayoffRequest",
           "BatchItem", "BatchResult", "evaluate_batch", "iter_batch", "iter_chunks", "group_requests")

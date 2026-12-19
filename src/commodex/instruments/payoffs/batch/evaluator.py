"""Ordered, bounded scalar evaluation over heterogeneous requests."""
from ..evaluation import PayoffEvaluationEngine
from .chunking import iter_chunks, ordered_map
from .error_handling import evaluate_item
from .requests import PayoffRequest
from .results import BatchResult
from .types import BatchOptions


def iter_batch(requests, *, options=BatchOptions(), engine_factory=PayoffEvaluationEngine):
    """Yield one result per chunk. Engine state and caches are local to a chunk."""
    def run(chunk):
        engine = engine_factory()
        items = []
        for request in chunk:
            if not isinstance(request, PayoffRequest):
                raise TypeError("Expected PayoffRequest")
            items.append(evaluate_item(engine, request, options.evaluation))
        return BatchResult(tuple(items))

    yield from ordered_map(run, iter_chunks(requests, options.chunk_size), options.workers)


def evaluate_batch(requests, **kwargs):
    """Collect the outputs in input order. Use iter_batch for bounded memory."""
    return BatchResult(tuple(item for block in iter_batch(requests, **kwargs) for item in block.items))

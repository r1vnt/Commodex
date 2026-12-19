"""Preserve scalar diagnostics and capture failures before scalar dispatch."""
from ..evaluation import EvaluationErrorPolicy, EvaluationErrorRecord
from .results import BatchItem


def evaluate_item(engine, request, options):
    try:
        outcome = engine.evaluate(request.payoff, request.context, options=options)
    except Exception as exc:
        if options.error_policy == EvaluationErrorPolicy.RAISE:
            raise
        error = EvaluationErrorRecord(payoff_id=request.request_id, stage="batch",
                                      error_type=type(exc).__name__, message=str(exc) or type(exc).__name__)
        return BatchItem(request.request_id, None, error)
    return BatchItem(request.request_id, outcome, outcome.error)

from ..evaluation.tracing import EvaluationTracer, EvaluationTraceRecord, get_evaluation_trace

__all__ = ("EvaluationTracer", "EvaluationTraceRecord", "get_evaluation_trace", "trace_steps")


def trace_steps(outcome):
    trace = getattr(outcome, "trace", None)
    return tuple((stage.stage_name, stage.status) for stage in getattr(trace, "stages", ()))

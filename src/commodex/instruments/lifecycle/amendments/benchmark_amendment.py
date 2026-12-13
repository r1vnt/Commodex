"""Replace the price reference on selected fixing chains."""

from .types import Amendment, AmendmentKind


def benchmark_amendment(event_ids, benchmark_id, **details):
    return Amendment(kind=AmendmentKind.BENCHMARK_CHANGE, event_ids=event_ids,
                     changes={"benchmark_id": benchmark_id}, **details)

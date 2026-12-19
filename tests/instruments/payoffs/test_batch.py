from datetime import UTC, datetime
from decimal import Decimal

import pytest

from commodex.instruments.payoffs.batch import (
    BatchOptions, EvaluationOptions, PayoffRequest, evaluate_batch, group_requests, iter_batch,
)
from commodex.instruments.payoffs.context import PayoffContext
from commodex.instruments.payoffs.vanilla import CallPayoff

T = datetime(2027, 1, 1, tzinfo=UTC)
CALL = CallPayoff(payoff_id="oil", currency="USD", reference_price_key="oil",
                  strike_price=Decimal(75), quantity=Decimal(1000))


def request(n, payoff=CALL):
    ctx = PayoffContext(evaluation_mode="scenario", effective_at=T, knowledge_time=T,
                        hypothetical_observations={"oil": Decimal(n)})
    return PayoffRequest(request_id=str(n), payoff=payoff, context=ctx)


@pytest.mark.parametrize("workers", [1, 3])
def test_ordered_batch(workers):
    requests = [request(n) for n in (50, 60, 75, 90, 120)]
    result = evaluate_batch(requests, options=BatchOptions(chunk_size=2, workers=workers))
    assert [item.request_id for item in result.items] == [r.request_id for r in requests]
    assert [i.outcome.result.components[0].amount for i in result.items] == [0, 0, 0, 15000, 45000]
    assert result.success_count == 5


def test_failure_and_grouping():
    requests = [request(80), request(81, object()), request(82)]
    groups = group_requests(requests)
    assert [i for i, _ in groups[CallPayoff]] == [0, 2]
    with pytest.raises((ValueError, TypeError, AttributeError)):
        evaluate_batch(requests)
    opts = BatchOptions(evaluation=EvaluationOptions(error_policy="collect_and_continue"))
    result = evaluate_batch(requests, options=opts)
    assert result.success_count == 2 and result.failure_count == 1
    assert result.errors == (result.items[1].error,)


def test_streaming_bound():
    seen = []
    def source():
        for n in range(100):
            seen.append(n)
            yield request(n)
    it = iter_batch(source(), options=BatchOptions(chunk_size=3, workers=2))
    assert next(it).success_count == 3
    assert seen == list(range(6))
    it.close()
    assert not evaluate_batch([]).items
    with pytest.raises(ValueError):
        BatchOptions(chunk_size=0)

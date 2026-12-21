from decimal import Decimal, InvalidOperation

_METRICS = frozenset((
    "payoff_per_unit", "gross_payoff", "realised_weight", "outstanding_weight", "total_weight",
    "accepted_count", "expected_count", "realised_average", "realised_weighted_sum",
))


def numerical_diagnostics(result):
    for diagnostic in result.diagnostics + tuple(d for c in result.components for d in c.diagnostics):
        key, _, raw = diagnostic.message.partition("=")
        if key in _METRICS:
            try:
                value = Decimal(raw)
            except InvalidOperation:
                continue
            if value.is_finite():
                yield key, value

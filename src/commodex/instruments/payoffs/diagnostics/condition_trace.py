def condition_trace(condition, context):
    decision = condition.evaluate_condition(context)
    return (None if decision.is_unknown else decision.is_true, tuple(decision.unresolved_keys))

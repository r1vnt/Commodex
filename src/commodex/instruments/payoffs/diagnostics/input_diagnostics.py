from ..evaluation.requirement_resolution import resolve_input_requirements


def input_diagnostics(payoff, context):
    """Names and coverage only. No input values or credentials are copied."""
    return resolve_input_requirements(payoff, context)

"""Explicit dimensionless normalisation precedes any multi-factor liquidity score."""

from decimal import Decimal, localcontext

from ..exceptions import InvalidRollSpecification, UnavailableObservation
from ..types import number


def calculate_liquidity_scores(
    factors, coefficients, *, normalisation="cross_sectional", historical_ranges=None
):
    if not factors or set(factors) != set(coefficients):
        raise InvalidRollSpecification(
            "Each liquidity factor requires an explicit coefficient."
        )
    universe = set(next(iter(factors.values())))
    if not universe or any(set(values) != universe for values in factors.values()):
        raise UnavailableObservation(
            "Missing liquidity factors; imputation requires an external explicit policy."
        )
    with localcontext() as ctx:
        ctx.prec = 34
        scores = {key: Decimal(0) for key in sorted(universe)}
        for factor, values in factors.items():
            values = {key: number(value) for key, value in values.items()}
            if normalisation == "cross_sectional":
                lo, hi = min(values.values()), max(values.values())
            elif normalisation == "historical":
                if historical_ranges is None or factor not in historical_ranges:
                    raise InvalidRollSpecification(
                        "Historical normalisation requires a point-in-time supplied range."
                    )
                lo, hi = map(number, historical_ranges[factor])
            else:
                raise InvalidRollSpecification(
                    "Raw dimensionally different liquidity factors cannot be combined."
                )
            if hi < lo:
                raise InvalidRollSpecification("Normalisation range is reversed.")
            for key, value in values.items():
                normal = Decimal(0) if hi == lo else (value - lo) / (hi - lo)
                scores[key] += number(coefficients[factor]) * normal
        return tuple(sorted(scores.items()))


def apply_liquidity_hysteresis(current_contract, scores, *, switch_margin):
    scores = {key: number(value) for key, value in scores}
    margin = number(switch_margin)
    if margin < 0 or current_contract not in scores:
        raise InvalidRollSpecification(
            "Hysteresis requires current score and nonnegative margin."
        )
    winner = min(scores, key=lambda key: (-scores[key], key))
    return (
        winner
        if scores[winner] > scores[current_contract] + margin
        else current_contract
    )

"""Decimal cumulative targets and incremental transfers are different objects."""

import itertools
from decimal import Decimal, localcontext

from .enums import RollWeightProfile
from .exceptions import InvalidRollSpecification
from .types import ContractWeight, WeightProfileSpec, number, positive_integer


def validate_weights(
    weights, *, total=Decimal(1), allow_negative=False, tolerance=Decimal("1e-28")
):
    weights = tuple(weights)
    values = tuple(
        number(v.weight if isinstance(v, ContractWeight) else v) for v in weights
    )
    tolerance, total = number(tolerance), number(total)
    if tolerance < 0:
        raise InvalidRollSpecification("Negative weight tolerance.")
    if not values or not allow_negative and any(v < 0 for v in values):
        raise InvalidRollSpecification("Invalid allocation weights.")
    with localcontext() as ctx:
        ctx.prec = 80
        if abs(sum(values, Decimal(0)) - total) > tolerance:
            raise InvalidRollSpecification(
                "Allocation does not conserve its declared total."
            )
    if weights and isinstance(weights[0], ContractWeight):
        ids = [v.contract_id for v in weights]
        if len(set(ids)) != len(ids):
            raise InvalidRollSpecification("Duplicate contract allocation.")
    return True


def normalise_weights(weights, *, total=Decimal(1), allow_negative=False, precision=34):
    values = tuple(number(v) for v in weights)
    if not values or not allow_negative and any(v < 0 for v in values):
        raise InvalidRollSpecification("Invalid normalisation inputs.")
    with localcontext() as ctx:
        ctx.prec = precision
        denominator = sum(values, Decimal(0))
        if denominator == 0:
            raise InvalidRollSpecification("Cannot normalise zero total weight.")
        result = [v * number(total) / denominator for v in values]
        result[-1] = number(total) - sum(result[:-1], Decimal(0))
        return tuple(result)


def _cos(value):
    term = result = Decimal(1)
    square = value * value
    for n in range(1, 1000):
        term *= -square / ((2 * n - 1) * (2 * n))
        previous = result
        result += term
        if previous == result:
            return result
    raise InvalidRollSpecification("Cosine series did not converge.")


def generate_roll_weights(spec):
    if not isinstance(spec, WeightProfileSpec):
        raise TypeError("Expected WeightProfileSpec.")
    with localcontext() as ctx:
        ctx.prec = spec.precision + 8
        n, kind = spec.transfer_steps, spec.profile_type
        p = Decimal(2) if spec.shape_parameter is None else spec.shape_parameter
        if (
            kind
            in (
                RollWeightProfile.FRONT_LOADED,
                RollWeightProfile.BACK_LOADED,
                RollWeightProfile.POWER,
            )
            and p <= 1
        ):
            raise InvalidRollSpecification("Power profile shape must exceed one.")
        if (
            kind in (RollWeightProfile.EXPONENTIAL, RollWeightProfile.LOGISTIC)
            and p <= 0
        ):
            raise InvalidRollSpecification(
                "Exponential/logistic shape must be positive."
            )
        if kind == RollWeightProfile.CUSTOM:
            values = spec.custom_weights
            if values is None or len(values) != n + 1:
                raise InvalidRollSpecification(
                    "N transfers require N+1 cumulative states."
                )
        else:
            values = []
            for k in range(n + 1):
                x = Decimal(k) / n
                if k == 0:
                    g = Decimal(0)
                elif k == n:
                    g = Decimal(1)
                elif kind == RollWeightProfile.LINEAR:
                    g = x
                elif kind == RollWeightProfile.IMMEDIATE:
                    g = Decimal(k >= spec.immediate_step)
                elif kind == RollWeightProfile.FRONT_LOADED:
                    g = 1 - (1 - x) ** p
                elif kind in (RollWeightProfile.BACK_LOADED, RollWeightProfile.POWER):
                    g = x**p
                elif kind == RollWeightProfile.SMOOTHSTEP:
                    g = 3 * x * x - 2 * x * x * x
                elif kind == RollWeightProfile.SMOOTHERSTEP:
                    g = 6 * x**5 - 15 * x**4 + 10 * x**3
                elif kind == RollWeightProfile.COSINE:
                    pi = Decimal(
                        "3.141592653589793238462643383279502884197169399375105820974944592307816406286208998628034825342117"
                    )
                    g = (1 - _cos(pi * x)) / 2
                elif kind == RollWeightProfile.EXPONENTIAL:
                    g = ((p * x).exp() - 1) / (p.exp() - 1)
                elif kind == RollWeightProfile.LOGISTIC:
                    sigmoid = lambda t: 1 / (1 + (-p * (t - Decimal("0.5"))).exp())
                    lo, hi = sigmoid(Decimal(0)), sigmoid(Decimal(1))
                    g = (sigmoid(x) - lo) / (hi - lo)
                else:
                    raise InvalidRollSpecification(
                        "Observation-dependent profiles require explicit point-in-time weights."
                    )
                values.append(
                    spec.initial_weight
                    + (spec.terminal_weight - spec.initial_weight) * g
                )
        ctx.prec = spec.precision
        result = tuple(+number(v) for v in values)
    if (
        abs(result[0] - spec.initial_weight) > spec.tolerance
        or abs(result[-1] - spec.terminal_weight) > spec.tolerance
    ):
        raise InvalidRollSpecification(
            "Cumulative profile endpoints do not match the specification."
        )
    if not spec.allow_negative_weights and any(v < 0 or v > 1 for v in result):
        raise InvalidRollSpecification(
            "Long-only cumulative weights must lie in [0,1]."
        )
    deltas = calculate_incremental_weights(result, precision=spec.precision)
    if spec.require_monotonicity:
        sign = 1 if spec.terminal_weight >= spec.initial_weight else -1
        if any(sign * v < -spec.tolerance for v in deltas):
            raise InvalidRollSpecification("Cumulative profile reverses direction.")
    if spec.maximum_step_transfer is not None and any(
        abs(v) > spec.maximum_step_transfer + spec.tolerance for v in deltas
    ):
        raise InvalidRollSpecification("Maximum step transfer exceeded.")
    return result


def calculate_incremental_weights(cumulative_weights, *, precision=34):
    values = tuple(number(v) for v in cumulative_weights)
    with localcontext() as ctx:
        ctx.prec = precision
        return tuple(b - a for a, b in itertools.pairwise(values))


def calculate_cumulative_weights(
    incremental_weights, *, initial_weight=Decimal(0), precision=34
):
    with localcontext() as ctx:
        ctx.prec = precision
        result = [number(initial_weight)]
        for delta in incremental_weights:
            result.append(result[-1] + number(delta))
        return tuple(result)


def interpolate_weights(weights, progress, *, precision=34):
    values, progress = tuple(number(v) for v in weights), number(progress)
    if len(values) < 2 or not 0 <= progress <= 1:
        raise InvalidRollSpecification("Invalid interpolation domain.")
    with localcontext() as ctx:
        ctx.prec = precision
        if progress == 1:
            return values[-1]
        index = progress * (len(values) - 1)
        left = int(index)
        return values[left] + (values[left + 1] - values[left]) * (index - left)


def resample_weight_profile(weights, transfer_steps, *, precision=34):
    positive_integer(transfer_steps)
    with localcontext() as ctx:
        ctx.prec = precision
        return tuple(
            interpolate_weights(
                weights, Decimal(k) / transfer_steps, precision=precision
            )
            for k in range(transfer_steps + 1)
        )


def redistribute_weights(
    current_weight, remaining_steps, *, terminal_weight=Decimal(1), precision=34
):
    return generate_roll_weights(
        WeightProfileSpec(
            transfer_steps=remaining_steps,
            initial_weight=number(current_weight),
            terminal_weight=number(terminal_weight),
            precision=precision,
        )
    )


def calculate_remaining_weights(weights, completed_steps):
    values = tuple(number(v) for v in weights)
    if type(completed_steps) is not int or not 0 <= completed_steps < len(values):
        raise InvalidRollSpecification("Invalid completed step count.")
    return tuple(v - values[completed_steps] for v in values[completed_steps:])


def compare_weight_profiles(left, right):
    left, right = tuple(map(number, left)), tuple(map(number, right))
    if len(left) != len(right):
        raise InvalidRollSpecification("Profiles must have equal observation counts.")
    return tuple(b - a for a, b in zip(left, right))


def generate_liquidity_weights(liquidity, *, precision=34):
    return normalise_weights(liquidity, precision=precision)


def _profile(kind):
    def generate(transfer_steps=5, **kwargs):
        return generate_roll_weights(
            WeightProfileSpec(
                profile_type=kind, transfer_steps=transfer_steps, **kwargs
            )
        )

    return generate


generate_linear_weights = _profile("linear")
generate_front_loaded_weights = _profile("front_loaded")
generate_back_loaded_weights = _profile("back_loaded")
generate_exponential_weights = _profile("exponential")
generate_logistic_weights = _profile("logistic")
generate_cosine_weights = _profile("cosine")
generate_smoothstep_weights = _profile("smoothstep")
generate_smootherstep_weights = _profile("smootherstep")


def generate_custom_weights(weights, **kwargs):
    weights = tuple(number(v) for v in weights)
    return generate_roll_weights(
        WeightProfileSpec(
            profile_type="custom",
            transfer_steps=len(weights) - 1,
            custom_weights=weights,
            **kwargs,
        )
    )


def generate_adaptive_weights(decisions, observation_provider, allocator):
    """Allocator sees a provider view pinned to each decision, never future records."""
    from ..lifecycle.types import instant
    from .observations.providers import ObservationView

    decisions = tuple(instant(t) for t in decisions)
    if tuple(sorted(set(decisions))) != decisions:
        raise InvalidRollSpecification(
            "Adaptive decisions must be strictly chronological."
        )
    if not callable(allocator):
        raise TypeError("Adaptive allocator must be a trusted callable.")
    return tuple(
        tuple(allocator(ObservationView(observation_provider, t), t)) for t in decisions
    )

"""Interpolation requires a caller-declared maturity anchor and distance basis."""

from decimal import Decimal, localcontext

from ..exceptions import InfeasibleRollError, InvalidRollSpecification
from ..types import ContractWeight, number


def validate_target_maturity(near, far, target):
    near, far, target = map(number, (near, far, target))
    if near < 0 or far <= near or not near <= target <= far:
        raise InfeasibleRollError(
            "Target maturity is not bracketed by distinct eligible maturities."
        )
    return True


def calculate_constant_maturity_weights(near, far, target, *, precision=34):
    near, far, target = map(number, (near, far, target))
    validate_target_maturity(near, far, target)
    with localcontext() as ctx:
        ctx.prec = precision
        second = (target - near) / (far - near)
        return Decimal(1) - second, second


def calculate_weighted_average_maturity(weights, maturities, *, precision=34):
    weights = tuple(
        number(w.weight if isinstance(w, ContractWeight) else w) for w in weights
    )
    maturities = tuple(map(number, maturities))
    if len(weights) != len(maturities) or not weights:
        raise InvalidRollSpecification("Maturity and weight dimensions differ.")
    with localcontext() as ctx:
        ctx.prec = precision
        total = sum(weights, Decimal(0))
        if total == 0:
            raise InvalidRollSpecification(
                "Weighted maturity is undefined for zero net exposure."
            )
        return sum((w * t for w, t in zip(weights, maturities)), Decimal(0)) / total


def get_maturity_bracketing_contracts(contracts, target, *, maturity_distance):
    target = number(target)
    values = sorted(
        ((number(maturity_distance(c)), c) for c in contracts),
        key=lambda p: (p[0], p[1].contract_id),
    )
    near = [pair for pair in values if pair[0] <= target]
    far = [pair for pair in values if pair[0] >= target]
    if not near or not far:
        raise InfeasibleRollError(
            "Eligible contract universe does not bracket target maturity."
        )
    if near[-1][0] == target:
        return (near[-1][1],)
    return near[-1][1], far[0][1]


def get_constant_maturity_deviation(weights, maturities, target):
    return calculate_weighted_average_maturity(weights, maturities) - number(target)


def generate_constant_maturity_schedule(
    decisions, contract_universe, *, target_maturity, maturity_distance, eligibility
):
    """Point-in-time target vectors. The caller supplies expiry/delivery/trading distance explicitly."""
    from ...lifecycle.types import instant

    result = []
    previous = None
    for decision in decisions:
        decision = instant(decision)
        if previous is not None and decision <= previous:
            raise InvalidRollSpecification(
                "Constant-maturity decisions must be chronological."
            )
        previous = decision
        universe = (
            tuple(contract_universe(decision))
            if callable(contract_universe)
            else tuple(contract_universe)
        )
        eligible = tuple(c for c in universe if eligibility(c, decision).eligible)
        measure = lambda c, decision=decision: maturity_distance(c, decision)
        bracket = get_maturity_bracketing_contracts(
            eligible, target_maturity, maturity_distance=measure
        )
        if len(bracket) == 1:
            weights = (ContractWeight(bracket[0].contract_id, Decimal(1)),)
        else:
            allocation = calculate_constant_maturity_weights(
                measure(bracket[0]), measure(bracket[1]), target_maturity
            )
            weights = tuple(
                ContractWeight(c.contract_id, w) for c, w in zip(bracket, allocation)
            )
        result.append((decision, weights))
    return tuple(result)

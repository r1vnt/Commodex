"""Deterministic transfer matrices retain gross intentions separately from net flows."""

from decimal import Decimal, localcontext

from .exceptions import InvalidRollSpecification
from .roll_weights import normalise_weights
from .types import ContractWeight, ExposureTransfer, number


def _mapping(weights):
    values = tuple(weights)
    if len({w.contract_id for w in values}) != len(values):
        raise InvalidRollSpecification("Duplicate contract weight.")
    return {w.contract_id: number(w.weight) for w in values}


def calculate_transfer_matrix(
    previous_weights, target_weights, *, tolerance=Decimal("1e-28"), precision=34
):
    previous, target = _mapping(previous_weights), _mapping(target_weights)
    with localcontext() as ctx:
        ctx.prec = precision
        ids = sorted(previous.keys() | target.keys())
        changes = {
            key: target.get(key, Decimal(0)) - previous.get(key, Decimal(0))
            for key in ids
        }
        if abs(sum(changes.values(), Decimal(0))) > number(tolerance):
            raise InvalidRollSpecification(
                "Transfer matrix cannot silently create or destroy allocated exposure."
            )
        sellers = [[key, -value] for key, value in changes.items() if value < 0]
        buyers = [[key, value] for key, value in changes.items() if value > 0]
        result = []
        i = j = 0
        while i < len(sellers) and j < len(buyers):
            amount = min(sellers[i][1], buyers[j][1])
            if amount:
                result.append(ExposureTransfer(sellers[i][0], buyers[j][0], amount))
            sellers[i][1] -= amount
            buyers[j][1] -= amount
            if sellers[i][1] == 0:
                i += 1
            if buyers[j][1] == 0:
                j += 1
        return tuple(result)


calculate_roll_transfers = calculate_transfer_matrix


def validate_transfer_matrix(
    previous_weights, target_weights, transfers, *, tolerance=Decimal("1e-28")
):
    previous, target = _mapping(previous_weights), _mapping(target_weights)
    with localcontext() as ctx:
        ctx.prec = 80
        actual = dict(previous)
        for transfer in transfers:
            if (
                transfer.source_contract_id not in previous.keys() | target.keys()
                or transfer.target_contract_id not in previous.keys() | target.keys()
            ):
                raise InvalidRollSpecification(
                    "Transfer references a contract outside the declared allocation universe."
                )
            actual[transfer.source_contract_id] = (
                actual.get(transfer.source_contract_id, Decimal(0)) - transfer.weight
            )
            actual[transfer.target_contract_id] = (
                actual.get(transfer.target_contract_id, Decimal(0)) + transfer.weight
            )
        if any(
            abs(actual.get(key, Decimal(0)) - target.get(key, Decimal(0)))
            > number(tolerance)
            for key in actual.keys() | target.keys()
        ):
            raise InvalidRollSpecification(
                "Transfer matrix does not reproduce the target allocation."
            )
    return True


def allocate_multiple_targets(contract_ids, weights):
    ids = tuple(contract_ids)
    values = normalise_weights(weights)
    if len(ids) != len(values) or len(set(ids)) != len(ids):
        raise InvalidRollSpecification("Allocation IDs and weights do not match.")
    return tuple(ContractWeight(key, value) for key, value in zip(ids, values))


allocate_multiple_sources = allocate_multiple_targets


def net_simultaneous_transfers(transfers):
    net = {}
    for transfer in transfers:
        net[transfer.source_contract_id] = (
            net.get(transfer.source_contract_id, Decimal(0)) - transfer.weight
        )
        net[transfer.target_contract_id] = (
            net.get(transfer.target_contract_id, Decimal(0)) + transfer.weight
        )
    return tuple(ContractWeight(key, value) for key, value in sorted(net.items()))


def validate_exposure_conservation(
    previous_weights, target_weights, *, tolerance=Decimal("1e-28")
):
    with localcontext() as ctx:
        ctx.prec = 80
        if abs(
            sum(_mapping(previous_weights).values(), Decimal(0))
            - sum(_mapping(target_weights).values(), Decimal(0))
        ) > number(tolerance):
            raise InvalidRollSpecification("Exposure is not conserved.")
    return True


def calculate_residual_allocations(target, actual):
    target, actual = _mapping(target), _mapping(actual)
    return tuple(
        ContractWeight(key, target.get(key, Decimal(0)) - actual.get(key, Decimal(0)))
        for key in sorted(target.keys() | actual.keys())
    )


def aggregate_roll_schedules(schedules):
    """Keep individual strategies; coincident instructions may be netted separately."""
    return tuple(
        sorted(schedules, key=lambda s: (s.start_timestamp, s.schedule_id, s.revision))
    )


def resolve_overlapping_rolls(schedules, *, policy="retain_intentions"):
    if policy != "retain_intentions":
        raise InvalidRollSpecification(
            "Overlapping intentions require an explicit external conflict resolver."
        )
    return aggregate_roll_schedules(schedules)

"""External instrument multipliers supply physical, monetary and risk equivalence."""

from decimal import (
    ROUND_CEILING,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Decimal,
    localcontext,
)

from ..lifecycle.types import instant
from .exceptions import InvalidRollSpecification, RollInformationLeakError
from .types import RollAllocationResult, number


def map_roll_exposure(
    weights,
    total_exposure,
    specifications,
    *,
    as_of,
    rounding_policy="exact",
    target_unit=None,
    target_currency=None,
    normaliser=None,
    residuals=None,
    optimiser=None,
):
    as_of = instant(as_of)
    total_exposure = number(total_exposure)
    specifications = tuple(specifications)
    by_id = {s.contract_id: s for s in specifications}
    if len(by_id) != len(specifications):
        raise InvalidRollSpecification("Duplicate exposure specification.")
    weights = tuple(weights)
    used = []
    if not weights or len({w.contract_id for w in weights}) != len(weights):
        raise InvalidRollSpecification(
            "Exposure mapping requires distinct contract allocations."
        )
    for weight in weights:
        if weight.contract_id not in by_id:
            raise InvalidRollSpecification("Missing external contract multiplier.")
        spec = by_id[weight.contract_id]
        if spec.known_at is None or spec.known_at > as_of:
            raise RollInformationLeakError(
                "Contract exposure specification was unavailable at the decision."
            )
        if (
            target_unit is not None
            and spec.unit != target_unit
            or target_currency is not None
            and spec.currency != target_currency
        ):
            if normaliser is None:
                raise InvalidRollSpecification(
                    "Unit/currency differences require an explicit normaliser."
                )
            original = spec
            spec = normaliser.normalise(spec, target_unit, target_currency, as_of)
            if (
                spec.contract_id != original.contract_id
                or spec.exposure_basis != original.exposure_basis
            ):
                raise InvalidRollSpecification(
                    "Normaliser changed instrument identity or exposure basis."
                )
            if spec.known_at is None or spec.known_at > as_of:
                raise RollInformationLeakError(
                    "Normalised exposure uses unavailable information."
                )
        used.append(spec)
    if len({(s.unit, s.currency, s.exposure_basis) for s in used}) > 1:
        raise InvalidRollSpecification(
            "All exposures must share an explicitly normalised basis, unit and currency."
        )
    modes = {
        "floor": ROUND_FLOOR,
        "ceiling": ROUND_CEILING,
        "nearest": ROUND_HALF_UP,
        "bankers": ROUND_HALF_EVEN,
        "residual_carry_forward": ROUND_HALF_EVEN,
        "largest_remainder": ROUND_FLOOR,
    }
    if rounding_policy not in (*modes, "exact", "minimum_tracking_error"):
        raise InvalidRollSpecification("Unknown contract rounding policy.")
    with localcontext() as ctx:
        ctx.prec = 50
        targets = [
            w.weight * total_exposure + number((residuals or {}).get(w.contract_id, 0))
            for w in weights
        ]
        quantities = [
            target / s.exposure_per_contract for target, s in zip(targets, used)
        ]
        if rounding_policy == "minimum_tracking_error":
            if not callable(optimiser):
                raise InvalidRollSpecification(
                    "Minimum tracking error requires an external allocator."
                )
            rounded = tuple(
                number(v)
                for v in optimiser(tuple(quantities), tuple(used), tuple(targets))
            )
            if len(rounded) != len(used):
                raise InvalidRollSpecification(
                    "Allocator returned incorrect dimensions."
                )
        else:
            rounded = []
            for quantity, spec in zip(quantities, used):
                lots = quantity / spec.lot_size
                if rounding_policy == "exact":
                    if lots != lots.to_integral_value():
                        raise InvalidRollSpecification(
                            "Exact allocation is not an eligible lot multiple."
                        )
                    rounded.append(quantity)
                else:
                    rounded.append(
                        lots.to_integral_value(rounding=modes[rounding_policy])
                        * spec.lot_size
                    )
            if rounding_policy == "largest_remainder":
                per_lot = [s.lot_size * s.exposure_per_contract for s in used]
                if len(set(per_lot)) != 1 or any(q < 0 for q in quantities):
                    raise InvalidRollSpecification(
                        "Largest remainder requires nonnegative quantities and equal exposure per lot; use an external optimiser otherwise."
                    )
                total_lots = (sum(targets, Decimal(0)) / per_lot[0]).to_integral_value(
                    rounding=ROUND_HALF_EVEN
                )
                remaining = int(
                    total_lots
                    - sum((q / s.lot_size for q, s in zip(rounded, used)), Decimal(0))
                )
                rank = sorted(
                    range(len(used)),
                    key=lambda i: (
                        -(
                            quantities[i] / used[i].lot_size
                            - rounded[i] / used[i].lot_size
                        ),
                        used[i].contract_id,
                    ),
                )
                for i in rank[:remaining]:
                    rounded[i] += used[i].lot_size
        result = []
        for w, s, target, theoretical, actual in zip(
            weights, used, targets, quantities, rounded
        ):
            if actual / s.lot_size != (actual / s.lot_size).to_integral_value():
                raise InvalidRollSpecification(
                    "Allocator returned an invalid lot multiple."
                )
            actual_exposure = actual * s.exposure_per_contract
            result.append(
                RollAllocationResult(
                    w.contract_id,
                    w.weight,
                    theoretical,
                    actual,
                    target,
                    actual_exposure,
                    target - actual_exposure,
                    rounding_policy,
                )
            )
        return tuple(result)

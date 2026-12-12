"""Selections rank supplied listed tenors; no synthetic next-month contracts."""

from decimal import Decimal
from functools import cmp_to_key

from ..lifecycle.types import instant
from ..tenors import tenor_to_date_range
from .enums import ContractSelectionType, ObservationType, TieBreakCriterion
from .exceptions import (
    InfeasibleRollError,
    InvalidRollSpecification,
    UnavailableObservation,
)
from .observations.providers import is_observation_available
from .types import ContractTieBreakPolicy


def _latest(provider, contract_id, kind, as_of, settings):
    if provider is None:
        raise UnavailableObservation(
            "Selection criterion requires a point-in-time observation provider."
        )
    value = provider.get_latest_observation(contract_id, kind, as_of)
    if (
        value is None
        or value.contract_id != contract_id
        or value.observation_type != kind
        or not is_observation_available(value, as_of, settings)
        or as_of - value.observation_period_end > settings.max_age
    ):
        raise UnavailableObservation("Selection observation is unavailable or stale.")
    return value


def select_roll_contracts(
    outgoing,
    contracts,
    selector,
    *,
    as_of,
    eligibility=None,
    observation_provider=None,
    settings=None,
    tie_break_policy=None,
    existing_allocations=(),
    priorities=None,
    extensions=None,
):
    from .types import ObservationSettings

    settings = ObservationSettings() if settings is None else settings
    tie_break_policy = (
        ContractTieBreakPolicy() if tie_break_policy is None else tie_break_policy
    )
    as_of = instant(as_of)
    candidates = [
        c
        for c in contracts
        if c.contract_id != outgoing.contract_id and c.maturity > outgoing.maturity
    ]
    if len({c.contract_id for c in candidates}) != len(candidates):
        raise InvalidRollSpecification("Duplicate contracts in roll universe.")
    if eligibility is not None:
        candidates = [c for c in candidates if eligibility(c).eligible]
    else:
        # No evidence of eligibility is equivalent to unknown, not eligible.
        raise InvalidRollSpecification(
            "Selection requires an explicit eligibility evaluator."
        )
    kind = selector.selection_type
    if kind == ContractSelectionType.SAME_SEASON:
        if outgoing.season is None:
            raise InvalidRollSpecification(
                "Same-season selection requires an explicit season identity."
            )
        candidates = [c for c in candidates if c.season == outgoing.season]
    if kind == ContractSelectionType.SAME_DELIVERY_MONTH:
        month = tenor_to_date_range(outgoing.reference.tenor).start.month
        candidates = [
            c
            for c in candidates
            if tenor_to_date_range(c.reference.tenor).start.month == month
        ]
    if kind in (
        ContractSelectionType.BENCHMARK_DESIGNATED,
        ContractSelectionType.MULTI_TARGET,
    ):
        if not selector.designated_contract_ids:
            raise InvalidRollSpecification(
                "Designated selection requires a versioned explicit contract inventory."
            )
        allowed = set(selector.designated_contract_ids)
        candidates = [c for c in candidates if c.contract_id in allowed]
        if {c.contract_id for c in candidates} != allowed:
            raise InfeasibleRollError(
                "A designated target is ineligible or unavailable."
            )
    if kind == ContractSelectionType.CUSTOM:
        if extensions is None:
            raise InvalidRollSpecification(
                "Custom selection requires trusted extension registration."
            )
        selected = tuple(
            extensions.evaluate(selector.custom_id, outgoing, tuple(candidates), as_of)
        )
        if any(c not in candidates for c in selected):
            raise InvalidRollSpecification(
                "Custom selector returned an ineligible contract."
            )
        return selected
    observation_kind = {
        ContractSelectionType.MOST_LIQUID: ObservationType.LIQUIDITY_SCORE,
        ContractSelectionType.HIGHEST_VOLUME: ObservationType.VOLUME,
        ContractSelectionType.HIGHEST_OPEN_INTEREST: ObservationType.OPEN_INTEREST,
        ContractSelectionType.MINIMUM_SPREAD: ObservationType.SPREAD,
        ContractSelectionType.MAXIMUM_DEPTH: ObservationType.MARKET_DEPTH,
        ContractSelectionType.CURVE_SCORE: ObservationType.CURVE_SCORE,
        ContractSelectionType.CARRY_SCORE: ObservationType.CARRY_SCORE,
    }.get(kind)
    cache = {}

    def measure(contract, criterion):
        key = contract.contract_id, criterion
        if key not in cache:
            factor = {
                TieBreakCriterion.VOLUME: ObservationType.VOLUME,
                TieBreakCriterion.OPEN_INTEREST: ObservationType.OPEN_INTEREST,
                TieBreakCriterion.SPREAD: ObservationType.SPREAD,
                TieBreakCriterion.MARKET_DEPTH: ObservationType.MARKET_DEPTH,
            }.get(criterion, criterion)
            cache[key] = _latest(
                observation_provider, contract.contract_id, factor, as_of, settings
            ).value
        return cache[key]

    existing = set(existing_allocations)
    priorities = priorities or {}

    def value(c, criterion):
        if criterion == TieBreakCriterion.MATURITY:
            return c.maturity
        if criterion == TieBreakCriterion.CONTRACT_ID:
            return c.contract_id
        if criterion == TieBreakCriterion.EXISTING_ALLOCATION:
            return 0 if c.contract_id in existing else 1
        if criterion == TieBreakCriterion.PRIORITY:
            if c.contract_id not in priorities:
                raise InvalidRollSpecification(
                    "Explicit priority is missing for a candidate."
                )
            return priorities[c.contract_id]
        return measure(c, criterion)

    def compare(a, b):
        if observation_kind is not None:
            x, y = measure(a, observation_kind), measure(b, observation_kind)
            if abs(x - y) > tie_break_policy.tolerance:
                return ((x > y) - (x < y)) * (
                    1 if kind == ContractSelectionType.MINIMUM_SPREAD else -1
                )
        elif kind == ContractSelectionType.NEAREST_TARGET_MATURITY:
            if selector.target_maturity is None:
                raise InvalidRollSpecification("Target maturity distance is required.")

            def distance(c):
                delta = c.maturity - as_of
                return abs(
                    Decimal(
                        (delta.days * 86400 + delta.seconds) * 1000000
                        + delta.microseconds
                    )
                    / Decimal(86400000000)
                    - selector.target_maturity
                )

            x, y = distance(a), distance(b)
            if x != y:
                return (x > y) - (x < y)
        for criterion, ascending in zip(
            tie_break_policy.criteria, tie_break_policy.ascending
        ):
            x, y = value(a, criterion), value(b, criterion)
            if isinstance(x, Decimal) and abs(x - y) <= tie_break_policy.tolerance:
                continue
            if x != y:
                return ((x > y) - (x < y)) * (1 if ascending else -1)
        return (a.contract_id > b.contract_id) - (a.contract_id < b.contract_id)

    # Tolerance comparisons can be non-transitive; canonical preordering makes the
    # documented stable comparison deterministic for any input permutation.
    candidates.sort(key=lambda c: c.contract_id)
    candidates.sort(key=cmp_to_key(compare))
    rank = (
        selector.deferred_rank - 1 if kind == ContractSelectionType.NTH_DEFERRED else 0
    )
    selected = tuple(candidates[rank : rank + selector.target_count])
    if len(selected) != selector.target_count:
        raise InfeasibleRollError("Insufficient eligible listed successors.")
    return selected


def select_roll_contract(*args, **kwargs):
    result = select_roll_contracts(*args, **kwargs)
    if len(result) != 1:
        raise InvalidRollSpecification(
            "Use select_roll_contracts for multiple targets."
        )
    return result[0]


def rank_contracts_by_volume(contracts, provider, *, as_of, settings=None):
    from .types import ObservationSettings

    settings = ObservationSettings() if settings is None else settings
    as_of = instant(as_of)
    return tuple(
        sorted(
            contracts,
            key=lambda c: (
                -_latest(
                    provider, c.contract_id, ObservationType.VOLUME, as_of, settings
                ).value,
                c.maturity,
                c.contract_id,
            ),
        )
    )


def rank_contracts_by_open_interest(contracts, provider, *, as_of, settings=None):
    from .types import ObservationSettings

    settings = ObservationSettings() if settings is None else settings
    as_of = instant(as_of)
    return tuple(
        sorted(
            contracts,
            key=lambda c: (
                -_latest(
                    provider,
                    c.contract_id,
                    ObservationType.OPEN_INTEREST,
                    as_of,
                    settings,
                ).value,
                c.maturity,
                c.contract_id,
            ),
        )
    )

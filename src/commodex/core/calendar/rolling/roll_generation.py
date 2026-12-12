"""Compose independent components into auditable immutable transfer instructions."""

from dataclasses import replace
from decimal import Decimal, localcontext
from itertools import islice

from ..lifecycle.types import instant
from .constraints import evaluate_step_constraints, validate_constraint_results
from .contract_selection import select_roll_contracts
from .deadlines import get_roll_deadline
from .eligibility import validate_roll_eligibility
from .enums import InfeasibleRollPolicy, RollScheduleStatus, RollWindowPolicy
from .exceptions import (
    InfeasibleRollError,
    InvalidRollSpecification,
    RollInformationLeakError,
    UnknownRollEligibility,
)
from .multi_contract import calculate_transfer_matrix
from .roll_weights import generate_roll_weights, normalise_weights
from .roll_windows import generate_roll_window
from .triggers import evaluate_roll_trigger
from .types import (
    ContractWeight,
    RollExecutionSchedule,
    RollSchedule,
    RollStep,
    RollStrategySpec,
    number,
)


def _transition_kind(contracts):
    listed = {
        c.reference.instrument_type.value in ("futures", "options") for c in contracts
    }
    if listed == {True}:
        return "listed_contract_roll"
    if listed == {False}:
        return "contractual_exposure_transition"
    return "mixed_instrument_transition"


def generate_roll_schedule(
    outgoing_contract,
    contract_universe,
    strategy,
    *,
    as_of,
    observation_provider=None,
    execution_windows=None,
    calendars=None,
    timezone=None,
    trade_date_resolver=None,
    date_cutoff_resolver=None,
    broker_deadlines=None,
    target_allocations=None,
    initial_weights=None,
    terminal_weights=None,
    constraint_metrics=None,
    trigger_at=None,
    date_context=None,
    fallback=None,
    extensions=None,
    schedule_id=None,
    calendar_versions=(),
    allow_projected=False,
    require_verified=True,
    additional_outgoing_contracts=(),
    holding_start=None,
):
    if not isinstance(strategy, RollStrategySpec):
        raise TypeError("Expected RollStrategySpec.")
    as_of = instant(as_of)
    if timezone is None and trade_date_resolver is None:
        raise InvalidRollSpecification("Roll decisions require an explicit date basis.")
    decision_date = (
        as_of.to_local(timezone).naive.date()
        if timezone
        else trade_date_resolver((outgoing_contract,), as_of, as_of)
    )
    if (
        not strategy.effective_from <= decision_date
        or strategy.effective_to is not None
        and decision_date >= strategy.effective_to
    ):
        raise InvalidRollSpecification(
            "Roll strategy is not effective on the decision date."
        )
    if (
        strategy.published_at is None
        or strategy.recorded_at is None
        or max(strategy.published_at, strategy.recorded_at) > as_of
    ):
        raise RollInformationLeakError(
            "The strategy version was not available at the decision."
        )
    inventory = (
        contract_universe.get_roll_contracts(
            outgoing_contract.reference.product_id, as_of
        )
        if hasattr(contract_universe, "get_roll_contracts")
        else contract_universe
    )
    universe = tuple(islice(iter(inventory), 100001))
    if len(universe) > 100000:
        raise InvalidRollSpecification(
            "Contract universe exceeds the bounded roll search."
        )
    sources = (outgoing_contract, *tuple(additional_outgoing_contracts))
    if len({c.contract_id for c in sources}) != len(sources):
        raise InvalidRollSpecification("Duplicate outgoing contracts.")
    source_ids = {c.contract_id for c in sources}
    universe = tuple(c for c in universe if c.contract_id not in source_ids)
    identifier = (
        schedule_id
        or f"{strategy.strategy_id}:{outgoing_contract.contract_id}:{as_of.isoformat()}"
    )
    selected = ()
    deadline = None
    from .observations.providers import ObservationAuditView

    if observation_provider is not None:
        observation_provider = ObservationAuditView(
            observation_provider, as_of, strategy.observation_settings
        )
    try:

        def eligibility(contract):
            available = contract.contract_id in (
                execution_windows or {}
            ) or contract.contract_id in (calendars or {})
            if require_verified and contract.contract_id in (execution_windows or {}):
                schedule = execution_windows[contract.contract_id]
                if not isinstance(schedule, RollExecutionSchedule):
                    raise RollInformationLeakError(
                        "Production roll windows require versioned, point-in-time execution schedules."
                    )
            if require_verified and contract.contract_id in (calendars or {}):
                calendar = calendars[contract.contract_id]
                if getattr(calendar, "as_of", None) != as_of:
                    raise RollInformationLeakError(
                        "Session calendar must be pinned to the roll decision."
                    )
            result = validate_roll_eligibility(
                contract,
                as_of=as_of,
                outgoing=None
                if contract.contract_id in source_ids
                else outgoing_contract,
                allow_projected=allow_projected,
                trading_available=available,
            )
            if require_verified and contract.lifecycle.verification_status not in (
                "independently_verified",
                "official_reference_verified",
            ):
                return replace(
                    result,
                    eligible=False,
                    unresolved_constraints=result.unresolved_constraints
                    + ("independent_lifecycle_verification",),
                )
            return result

        for source in sources:
            original = eligibility(source)
            if not original.eligible:
                raise UnknownRollEligibility(
                    "Outgoing eligibility failed: "
                    + ", ".join(
                        original.failed_constraints + original.unresolved_constraints
                    )
                )
            if require_verified:
                method = source.lifecycle.settlement_method.value
                if method == "unknown":
                    raise UnknownRollEligibility("Settlement method is unknown.")
                physical = method == "physical"
                if method in ("mixed", "optional"):
                    if strategy.settlement_election is None:
                        raise UnknownRollEligibility(
                            "Explicit settlement election is required."
                        )
                    physical = strategy.settlement_election == "physical"
                if physical and not strategy.allow_delivery_exposure:
                    if strategy.position_side is None:
                        raise UnknownRollEligibility(
                            "Physical notice/delivery avoidance requires an explicit position side."
                        )
                    if not any(
                        c.kind == "event_deadline"
                        and c.severity.value == "hard"
                        and c.applies_to in ("all", "outgoing")
                        and c.event_type in ("FND", "FPD", "FDD", "DEL_START")
                        for c in strategy.constraints
                    ):
                        raise UnknownRollEligibility(
                            "Physical delivery avoidance requires reviewed product-specific notice, position or delivery constraints."
                        )
        selected = select_roll_contracts(
            outgoing_contract,
            universe,
            strategy.selector,
            as_of=as_of,
            eligibility=eligibility,
            observation_provider=observation_provider,
            settings=strategy.observation_settings,
            tie_break_policy=strategy.tie_break_policy,
            extensions=extensions,
        )
        from .deadlines import RollDeadline

        bounds = tuple(
            get_roll_deadline(
                source,
                strategy.constraints,
                as_of=as_of,
                calendars=calendars,
                date_cutoff_resolver=date_cutoff_resolver,
                broker_deadlines=broker_deadlines,
                role="outgoing" if source.contract_id in source_ids else "incoming",
            )
            for source in (*sources, *selected)
        )
        deadlines = RollDeadline(
            min((b.timestamp for b in bounds if b.timestamp is not None), default=None),
            tuple(pair for b in bounds for pair in b.constraints),
            (),
        )
        deadline = deadlines.timestamp
        trigger = evaluate_roll_trigger(
            strategy.trigger,
            outgoing_contract,
            selected[0],
            as_of=as_of,
            observation_provider=observation_provider,
            observation_policy=strategy.observation_policy,
            settings=strategy.observation_settings,
            trigger_at=deadline
            if trigger_at is None
            and strategy.trigger.trigger_type.value == "earliest_deadline"
            else trigger_at,
            date_context=date_context,
            fallback=fallback,
            extensions=extensions,
            holding_start=holding_start,
        )
        if observation_provider is not None:
            trigger = replace(
                trigger,
                observation_ids=tuple(sorted(observation_provider.observation_ids)),
            )
        if trigger.triggered is not True:
            status = (
                RollScheduleStatus.DEFERRED
                if trigger.triggered is None
                else RollScheduleStatus.PLANNED
            )
            initial = (
                tuple(
                    ContractWeight(c.contract_id, w * strategy.allocation_total)
                    for c, w in zip(sources, normalise_weights([1] * len(sources)))
                )
                if initial_weights is None
                else tuple(initial_weights)
            )
            return RollSchedule(
                identifier,
                strategy.strategy_id,
                strategy.version,
                tuple(c.contract_id for c in sources),
                tuple(c.contract_id for c in selected),
                strategy.exposure_basis,
                initial,
                initial,
                (),
                as_of,
                as_of,
                deadline,
                as_of,
                status=status,
                warnings=trigger.warnings,
                provenance=strategy.provenance,
                recorded_at=as_of,
                trace=trigger.trace,
                strategy_spec=strategy,
                transition_kind=_transition_kind((*sources, *selected)),
            )
        spec = strategy.window
        if strategy.infeasible_policy == InfeasibleRollPolicy.COMPRESS_WINDOW:
            spec = replace(spec, policy=RollWindowPolicy.COMPRESS)
        windows = generate_roll_window(
            spec,
            (*sources, *selected),
            as_of=as_of,
            hard_deadline=deadline,
            execution_windows=execution_windows,
            calendars=calendars,
            timezone=timezone,
            trade_date_resolver=trade_date_resolver,
        )
        profile = strategy.weight_profile
        if len(windows) != profile.transfer_steps:
            profile = replace(profile, transfer_steps=len(windows))
        if len(windows) * (len(sources) + len(selected)) > 1000000:
            raise InvalidRollSpecification(
                "Roll plan exceeds the allocation node limit."
            )
        if profile.profile_type.value == "liquidity_weighted":
            from .contract_selection import _latest
            from .enums import ObservationType

            if target_allocations is None:
                observations = tuple(
                    _latest(
                        observation_provider,
                        c.contract_id,
                        ObservationType.LIQUIDITY_SCORE,
                        as_of,
                        strategy.observation_settings,
                    )
                    for c in selected
                )
                ratios = normalise_weights(
                    tuple(o.value for o in observations), precision=profile.precision
                )
                target_allocations = {
                    c.contract_id: w for c, w in zip(selected, ratios)
                }
            profile = replace(profile, profile_type="linear")
            if observation_provider is not None:
                trigger = replace(
                    trigger,
                    observation_ids=tuple(sorted(observation_provider.observation_ids)),
                )
        cumulative = generate_roll_weights(profile)
        with localcontext() as ctx:
            ctx.prec = profile.precision
            initial = (
                tuple(
                    ContractWeight(c.contract_id, w * strategy.allocation_total)
                    for c, w in zip(sources, normalise_weights([1] * len(sources)))
                )
                if initial_weights is None
                else tuple(initial_weights)
            )
            if terminal_weights is None:
                ratios = (
                    normalise_weights([1] * len(selected))
                    if target_allocations is None
                    else tuple(
                        number(target_allocations[c.contract_id]) for c in selected
                    )
                )
                terminal = tuple(
                    ContractWeight(c.contract_id, w * strategy.allocation_total)
                    for c, w in zip(selected, ratios)
                )
            else:
                terminal = tuple(terminal_weights)
            left = {w.contract_id: w.weight for w in initial}
            right = {w.contract_id: w.weight for w in terminal}
            if set(left) - source_ids or set(right) - {c.contract_id for c in selected}:
                raise InvalidRollSpecification(
                    "Allocation references a contract outside the validated roll participants."
                )
            from .roll_weights import validate_weights

            validate_weights(
                initial,
                total=strategy.allocation_total,
                allow_negative=profile.allow_negative_weights,
                tolerance=profile.tolerance,
            )
            validate_weights(
                terminal,
                total=strategy.allocation_total,
                allow_negative=profile.allow_negative_weights,
                tolerance=profile.tolerance,
            )
            if strategy.maximum_gross_weight is not None and any(
                sum((abs(w.weight) for w in vector), Decimal(0))
                > strategy.maximum_gross_weight
                for vector in (initial, terminal)
            ):
                raise InfeasibleRollError("Maximum gross allocation exceeded.")
            if profile.initial_weight != 0 or profile.terminal_weight != 1:
                raise InvalidRollSpecification(
                    "A complete transition profile must run from zero to one; partial exposure belongs in the terminal allocation."
                )
            previous = initial
            steps = []
            for k, (window, progress) in enumerate(zip(windows, cumulative[1:]), 1):
                target = tuple(
                    ContractWeight(
                        key,
                        left.get(key, Decimal(0)) * (1 - progress)
                        + right.get(key, Decimal(0)) * progress,
                    )
                    for key in sorted(left.keys() | right.keys())
                )
                transfers = calculate_transfer_matrix(
                    previous,
                    target,
                    precision=profile.precision,
                    tolerance=profile.tolerance,
                )
                metrics = (
                    constraint_metrics(k, window, target)
                    if callable(constraint_metrics)
                    else constraint_metrics
                )
                results = evaluate_step_constraints(
                    strategy.constraints,
                    transfers=transfers,
                    intervals=window.intervals,
                    metrics=metrics,
                )
                validate_constraint_results(results)
                steps.append(
                    RollStep(
                        f"{identifier}:{k}",
                        k,
                        window.trade_date,
                        as_of,
                        window.intervals,
                        previous,
                        target,
                        transfers,
                        constraint_results=results,
                        observation_ids=trigger.observation_ids,
                    )
                )
                previous = target
        warnings = trigger.warnings
        if len(windows) != strategy.window.transfer_steps:
            warnings += (
                "Roll window compressed; weights were regenerated and constraints revalidated.",
            )
        if not require_verified:
            warnings += ("Independent lifecycle verification was explicitly disabled.",)
        status = (
            RollScheduleStatus.PROJECTED
            if any(c.is_projected for c in (*sources, *selected))
            else RollScheduleStatus.TRIGGERED
        )
        calendar_versions = tuple(calendar_versions) + tuple(
            f"{record.contract_id}:{record.calendar_version}:{record.registry_hash}:{record.timezone_version}"
            for record in (execution_windows or {}).values()
            if isinstance(record, RollExecutionSchedule)
        )
        if strategy.methodology is not None:
            calendar_versions += (
                f"{strategy.methodology.calendar_id}:{strategy.methodology.calendar_version}",
            )
        result = RollSchedule(
            identifier,
            strategy.strategy_id,
            strategy.version,
            tuple(c.contract_id for c in sources),
            tuple(c.contract_id for c in selected),
            strategy.exposure_basis,
            initial,
            terminal,
            tuple(steps),
            windows[0].intervals.intervals[0].start,
            windows[-1].intervals.intervals[-1].end,
            deadline,
            as_of,
            tuple(calendar_versions),
            tuple(c.lifecycle.content_hash for c in (*sources, *selected)),
            status,
            warnings,
            strategy.provenance,
            recorded_at=as_of,
            trace=trigger.trace
            + (
                ("deadlines", deadlines.constraints),
                ("profile", profile.profile_id, profile.precision),
                (
                    "participants",
                    tuple(
                        (
                            c.contract_id,
                            c.reference.tenor,
                            c.maturity,
                            c.maturity_anchor,
                            c.listed_at,
                            c.listing_known_at,
                        )
                        for c in (*sources, *selected)
                    ),
                ),
            ),
            strategy_spec=strategy,
            transition_kind=_transition_kind((*sources, *selected)),
        )
        from .validation import validate_roll_schedule

        validate_roll_schedule(result, tolerance=profile.tolerance)
        return result
    except (InfeasibleRollError, UnknownRollEligibility) as exc:
        if (
            strategy.infeasible_policy
            in (InfeasibleRollPolicy.RAISE, InfeasibleRollPolicy.COMPRESS_WINDOW)
            and strategy.window.policy != RollWindowPolicy.DEFER
        ):
            raise
        if (
            strategy.infeasible_policy == InfeasibleRollPolicy.SELECT_ALTERNATIVE
            and selected
        ):
            remaining = tuple(
                c
                for c in universe
                if c.contract_id not in {t.contract_id for t in selected}
            )
            for _ in range(min(len(remaining), 64)):
                if not remaining:
                    break
                try:
                    result = generate_roll_schedule(
                        outgoing_contract,
                        remaining,
                        replace(strategy, infeasible_policy="raise"),
                        as_of=as_of,
                        observation_provider=observation_provider,
                        execution_windows=execution_windows,
                        calendars=calendars,
                        timezone=timezone,
                        trade_date_resolver=trade_date_resolver,
                        date_cutoff_resolver=date_cutoff_resolver,
                        broker_deadlines=broker_deadlines,
                        target_allocations=target_allocations,
                        initial_weights=initial_weights,
                        terminal_weights=terminal_weights,
                        constraint_metrics=constraint_metrics,
                        trigger_at=trigger_at,
                        date_context=date_context,
                        fallback=fallback,
                        extensions=extensions,
                        schedule_id=identifier,
                        calendar_versions=calendar_versions,
                        allow_projected=allow_projected,
                        require_verified=require_verified,
                        additional_outgoing_contracts=sources[1:],
                        holding_start=holding_start,
                    )
                    return replace(
                        result,
                        strategy_spec=strategy,
                        trace=result.trace
                        + (
                            (
                                "alternative_target",
                                tuple(c.contract_id for c in selected),
                                result.incoming_contracts,
                                str(exc),
                            ),
                        ),
                        warnings=result.warnings
                        + (
                            "An alternative eligible successor was selected under the configured policy.",
                        ),
                    )
                except (InfeasibleRollError, UnknownRollEligibility):
                    # Remove the next ranked candidate using the same deterministic selector.
                    try:
                        rejected = select_roll_contracts(
                            outgoing_contract,
                            remaining,
                            strategy.selector,
                            as_of=as_of,
                            eligibility=eligibility,
                            observation_provider=observation_provider,
                            settings=strategy.observation_settings,
                            tie_break_policy=strategy.tie_break_policy,
                            extensions=extensions,
                        )
                    except InfeasibleRollError:
                        break
                    remaining = tuple(
                        c
                        for c in remaining
                        if c.contract_id not in {t.contract_id for t in rejected}
                    )
        # Alternative targets, reduced exposure and external decisions require
        # explicit caller-supplied amendments; hard constraints are never relaxed.
        initial = (
            tuple(
                ContractWeight(c.contract_id, w * strategy.allocation_total)
                for c, w in zip(sources, normalise_weights([1] * len(sources)))
            )
            if initial_weights is None
            else tuple(initial_weights)
        )
        return RollSchedule(
            identifier,
            strategy.strategy_id,
            strategy.version,
            tuple(c.contract_id for c in sources),
            tuple(c.contract_id for c in selected),
            strategy.exposure_basis,
            initial,
            initial,
            (),
            as_of,
            as_of,
            deadline,
            as_of,
            status=RollScheduleStatus.DEFERRED
            if strategy.window.policy == RollWindowPolicy.DEFER
            else RollScheduleStatus.INFEASIBLE,
            warnings=(
                str(exc),
                f"Requested infeasible policy: {strategy.infeasible_policy.value}; no unapproved replacement exposure was assumed.",
            ),
            provenance=strategy.provenance,
            recorded_at=as_of,
            strategy_spec=strategy,
            transition_kind=_transition_kind((*sources, *selected)),
        )


generate_weighted_roll_schedule = generate_roll_schedule


def generate_multi_contract_roll(
    outgoing_contracts, contract_universe, strategy, **kwargs
):
    sources = tuple(outgoing_contracts)
    if not sources:
        raise InvalidRollSpecification("At least one outgoing contract is required.")
    return generate_roll_schedule(
        sources[0],
        contract_universe,
        strategy,
        additional_outgoing_contracts=sources[1:],
        **kwargs,
    )

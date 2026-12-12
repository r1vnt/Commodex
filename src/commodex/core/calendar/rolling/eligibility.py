"""Unknown eligibility stays unknown; commodity identity never implies a listed future."""

from ..lifecycle.enums import InstrumentType
from ..lifecycle.types import instant
from .exceptions import RollInformationLeakError
from .types import ContractEligibilityResult, RollContract


def validate_roll_eligibility(
    contract,
    *,
    as_of,
    outgoing=None,
    allow_projected=False,
    trading_available=None,
    minimum_maturity=None,
):
    if not isinstance(contract, RollContract):
        raise TypeError(
            "Supply a RollContract with explicit listing and lifecycle evidence."
        )
    as_of = instant(as_of)
    satisfied, failed, unknown = [], [], []
    if contract.lifecycle.as_of is None:
        unknown.append("lifecycle_information_cutoff")
    elif contract.lifecycle.as_of > as_of:
        raise RollInformationLeakError("Lifecycle uses information after the decision.")
    else:
        satisfied.append("lifecycle_information_cutoff")
    if (
        contract.lifecycle.recorded_as_of is not None
        and contract.lifecycle.recorded_as_of > as_of
    ):
        raise RollInformationLeakError(
            "Lifecycle system-recorded cutoff is after the roll decision."
        )
    if contract.reference.instrument_type in (
        InstrumentType.FUTURES,
        InstrumentType.OPTIONS,
    ):
        if contract.listed_at is None or contract.listing_known_at is None:
            unknown.append("confirmed_listing")
        elif contract.listed_at > as_of or contract.listing_known_at > as_of:
            failed.append("confirmed_listing")
        else:
            satisfied.append("confirmed_listing")
    if contract.is_projected and not allow_projected:
        failed.append("projected_listing")
    termination = [
        e
        for e in contract.lifecycle.events
        if e.event_type.value in ("LTT", "LTD", "OPT_LTD")
        and e.applicability.value != "not_applicable"
    ]
    if (
        contract.reference.instrument_type
        in (InstrumentType.FUTURES, InstrumentType.OPTIONS)
        and not termination
    ):
        unknown.append("trading_termination")
    from ..types import UTCTimestamp

    if any(isinstance(e.value, UTCTimestamp) and e.value <= as_of for e in termination):
        failed.append("trading_terminated")
    if termination and not any(isinstance(e.value, UTCTimestamp) for e in termination):
        unknown.append("exact_trading_termination")
    suspensions = [
        e.value
        for e in contract.lifecycle.events
        if e.event_type.value == "SUSP"
        and isinstance(e.value, UTCTimestamp)
        and e.value <= as_of
    ]
    resumptions = [
        e.value
        for e in contract.lifecycle.events
        if e.event_type.value == "RESUME"
        and isinstance(e.value, UTCTimestamp)
        and e.value <= as_of
    ]
    if suspensions and (not resumptions or max(suspensions) > max(resumptions)):
        failed.append("scheduled_suspension")
    if contract.maturity <= as_of:
        failed.append("remaining_maturity")
    elif minimum_maturity is not None and contract.maturity - as_of < minimum_maturity:
        failed.append("minimum_maturity")
    else:
        satisfied.append("remaining_maturity")
    if outgoing is not None:
        same = outgoing.reference.product_id == contract.reference.product_id
        compatible = (
            same
            or outgoing.exposure_group is not None
            and outgoing.exposure_group == contract.exposure_group
        )
        (satisfied if compatible else failed).append("explicit_exposure_compatibility")
        if outgoing.contract_id == contract.contract_id:
            failed.append("distinct_replacement")
    if trading_available is None:
        unknown.append("trading_availability")
    else:
        (satisfied if trading_available else failed).append("trading_availability")
    return ContractEligibilityResult(
        contract.contract_id,
        not failed and not unknown,
        tuple(satisfied),
        tuple(failed),
        tuple(unknown),
        as_of,
        as_of,
        contract.lifecycle.definition.provenance
        if contract.lifecycle.definition
        else (),
    )


def is_roll_eligible(contract, **kwargs):
    return validate_roll_eligibility(contract, **kwargs).eligible


def get_eligibility_failures(result):
    return result.failed_constraints + result.unresolved_constraints


def explain_contract_eligibility(contract, **kwargs):
    return validate_roll_eligibility(contract, **kwargs)


def get_contract_eligibility_score(result):
    total = (
        len(result.satisfied_constraints)
        + len(result.failed_constraints)
        + len(result.unresolved_constraints)
    )
    from decimal import Decimal

    return Decimal(len(result.satisfied_constraints)) / total if total else Decimal(0)


def get_eligible_roll_contracts(contracts, **kwargs):
    return tuple(c for c in contracts if is_roll_eligible(c, **kwargs))


def get_ineligible_roll_contracts(contracts, **kwargs):
    return tuple(c for c in contracts if not is_roll_eligible(c, **kwargs))


def filter_contracts_by_maturity(contracts, *, minimum=None, maximum=None):
    return tuple(
        c
        for c in contracts
        if (minimum is None or c.maturity >= instant(minimum))
        and (maximum is None or c.maturity <= instant(maximum))
    )


def _event_filter(contracts, event_types, after):
    from ..types import UTCTimestamp

    after = instant(after)
    result = []
    for c in contracts:
        events = [e for e in c.lifecycle.events if e.event_type.value in event_types]
        if events and all(
            e.applicability.value == "not_applicable"
            or isinstance(e.value, UTCTimestamp)
            and e.value > after
            for e in events
        ):
            result.append(c)
    return tuple(result)


def filter_contracts_by_notice(contracts, *, after):
    return _event_filter(contracts, ("FND", "FPD"), after)


def filter_contracts_by_delivery(contracts, *, after):
    return _event_filter(contracts, ("FDD", "DEL_START"), after)


def filter_contracts_by_liquidity(contracts, scores, *, minimum):
    from .types import number

    return tuple(
        c
        for c in contracts
        if c.contract_id in scores and number(scores[c.contract_id]) >= number(minimum)
    )


def filter_contracts_by_trading_availability(contracts, predicate):
    return tuple(c for c in contracts if predicate(c) is True)

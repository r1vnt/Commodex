"""Batch operations delegate to the scalar engine and its existing batch policies."""

from ..batch import batch_map


def get_contract_lifecycles_batch(contracts, *, calculation_options=None, **batch):
    from ..contract_dates import get_contract_lifecycle

    options = {} if calculation_options is None else dict(calculation_options)
    return batch_map(
        lambda contract: get_contract_lifecycle(contract, **options), contracts, **batch
    )


def get_contract_events_batch(lifecycles, event_types, **batch):
    from .queries import get_contract_event

    return batch_map(get_contract_event, lifecycles, event_types, **batch)


def get_lifecycle_states_batch(lifecycles, timestamps, **batch):
    from .queries import get_lifecycle_state

    return batch_map(get_lifecycle_state, lifecycles, timestamps, **batch)


def get_lifecycle_coverage_batch(lifecycles, **batch):
    from .queries import get_lifecycle_coverage

    return batch_map(get_lifecycle_coverage, lifecycles, **batch)


def validate_contract_lifecycles_batch(lifecycles, **batch):
    from .queries import validate_contract_lifecycle

    return batch_map(validate_contract_lifecycle, lifecycles, **batch)


def _dates(event_type):
    def calculate(contracts, *, calculation_options=None, **batch):
        from ..contract_dates import get_contract_lifecycle
        from .queries import event_value

        options = {} if calculation_options is None else dict(calculation_options)
        return batch_map(
            lambda contract: event_value(
                get_contract_lifecycle(contract, **options), event_type
            ),
            contracts,
            **batch,
        )

    return calculate


calculate_expiry_dates_batch = _dates("EXP")
calculate_notice_dates_batch = _dates("FND")
calculate_delivery_dates_batch = _dates("FDD")
calculate_settlement_dates_batch = _dates("FSD")
calculate_exercise_dates_batch = _dates("EXD")


def _times(event_type):
    def calculate(lifecycles, timestamps, **batch):
        from .queries import time_to_event

        return batch_map(
            lambda lifecycle, at: time_to_event(lifecycle, event_type, at),
            lifecycles,
            timestamps,
            **batch,
        )

    return calculate


get_times_to_expiry_batch = _times("EXP")
get_times_to_notice_batch = _times("FND")

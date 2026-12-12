"""The shared batch engine preserves scalar rolling semantics and per-item errors."""

from ..batch import batch_map


def generate_roll_schedules_batch(requests, **options):
    from .roll_generation import generate_roll_schedule

    return batch_map(
        lambda request: generate_roll_schedule(**request), requests, **options
    )


def validate_roll_schedules_batch(schedules, **options):
    from .validation import validate_roll_schedule

    return batch_map(validate_roll_schedule, schedules, **options)


def get_roll_states_batch(schedules, timestamps, **options):
    from .roll_states import get_roll_state

    return batch_map(
        lambda schedule, at: get_roll_state(schedule, as_of=at),
        schedules,
        timestamps,
        **options,
    )

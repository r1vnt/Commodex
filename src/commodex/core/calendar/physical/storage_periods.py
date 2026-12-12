"""Facility-specific injection/withdrawal schedules; no inventory model."""

from .windows import PhysicalWindow, resolve_window


def storage_period(window_id, *, operation, facility_id, tenor, convention, **metadata):
    if operation not in ("injection", "withdrawal"):
        raise ValueError("Storage operation must be injection or withdrawal.")
    return PhysicalWindow(
        window_id, operation, facility_id, tenor, convention, **metadata
    )


def resolve_storage_period(window, *, facility_id, context):
    return resolve_window(
        window, context=context, scope_id=facility_id, kinds=("injection", "withdrawal")
    )

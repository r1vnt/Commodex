"""Commodity/region-specific crop, planting, harvest and marketing windows."""

from .windows import PhysicalWindow, resolve_window


def agricultural_season(
    window_id, *, kind, commodity_id, region_id, tenor, convention, **metadata
):
    if kind not in ("crop", "planting", "harvest", "marketing"):
        raise ValueError("Unknown agricultural operation.")
    return PhysicalWindow(
        window_id, kind, f"{commodity_id}:{region_id}", tenor, convention, **metadata
    )


def resolve_agricultural_season(window, *, commodity_id, region_id, context):
    from ..periods.exceptions import IncompatiblePeriodError

    if context.commodity_id != commodity_id:
        raise IncompatiblePeriodError(
            "Agricultural commodity must match the explicit calculation context."
        )
    return resolve_window(
        window,
        context=context,
        scope_id=f"{commodity_id}:{region_id}",
        kinds=("crop", "planting", "harvest", "marketing"),
    )

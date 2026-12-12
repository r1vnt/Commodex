from ..batch import Scalar, batch_map


def _groups(values):
    """A collection of contractual components is one cell, not another axis."""
    if isinstance(values, Scalar):
        return values
    if isinstance(values, (list, tuple)):
        cells = [
            Scalar(tuple(v)) if isinstance(v, (list, tuple)) else v for v in values
        ]
        return tuple(cells) if isinstance(values, tuple) else cells
    return values


def parse_pricing_periods_batch(values, *, context=None, profile=None, **batch):
    from .resolution import parse_pricing_period

    return batch_map(
        lambda value: parse_pricing_period(value, context=context, profile=profile),
        values,
        **batch,
    )


def resolve_pricing_periods_batch(
    values, *, context=None, contexts=None, profile=None, **batch
):
    from .resolution import resolve_pricing_period

    if contexts is not None:
        if context is not None:
            raise ValueError("Choose scalar context or context batch.")
        return batch_map(
            lambda value, ctx: resolve_pricing_period(
                value, context=ctx, profile=profile
            ),
            values,
            contexts,
            **batch,
        )
    return batch_map(
        lambda value: resolve_pricing_period(value, context=context, profile=profile),
        values,
        **batch,
    )


def decompose_periods_batch(periods, *, options=None, **batch):
    from .decomposition import decompose_period

    return batch_map(
        lambda period: decompose_period(period, **(options or {})), periods, **batch
    )


def compose_periods_batch(period_groups, **batch):
    from .arithmetic import compose_period

    return batch_map(compose_period, _groups(period_groups), **batch)


def intersect_periods_batch(first, second, **batch):
    from .arithmetic import intersect_periods

    return batch_map(intersect_periods, first, second, **batch)


def calculate_period_weights_batch(
    parents, component_groups, *, method="delivery_hours", options=None, **batch
):
    from .weights.base import calculate_period_weights

    return batch_map(
        lambda parent, parts: calculate_period_weights(
            parent, parts, method, **(options or {})
        ),
        parents,
        _groups(component_groups),
        **batch,
    )


def calculate_delivery_hours_batch(periods, **batch):
    from ..delivery_periods import get_period_delivery_hours

    return batch_map(get_period_delivery_hours, periods, **batch)


def calculate_pricing_days_batch(periods, fixing_schedules, **batch):
    from .weights.base import calculate_period_weight

    return batch_map(
        lambda p, f: calculate_period_weight(p, "pricing_days", fixings=f).raw_weight,
        periods,
        fixing_schedules,
        **batch,
    )


def get_remaining_periods_batch(periods, references, **batch):
    from .arithmetic import get_remaining_period

    return batch_map(get_remaining_period, periods, references, **batch)


def build_aggregation_matrices_batch(
    period_groups, atomic_groups, *, options=None, **batch
):
    from .alignment import build_period_aggregation_matrix

    return batch_map(
        lambda periods, atoms: build_period_aggregation_matrix(
            periods, atoms, **(options or {})
        ),
        _groups(period_groups),
        _groups(atomic_groups),
        **batch,
    )


def validate_pricing_periods_batch(periods, **batch):
    from ..pricing_periods import validate_pricing_period

    return batch_map(validate_pricing_period, periods, **batch)

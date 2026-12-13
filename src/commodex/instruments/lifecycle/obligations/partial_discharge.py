"""Accumulate evidence in the original currency or physical unit."""

from .discharge import _discharge


def record_partial_discharge(state, obligation_id, *, event, **terms):
    return _discharge(state, obligation_id, event, partial=True, **terms)

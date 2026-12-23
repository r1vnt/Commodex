"""Resolution cutoff and fixing availability.

The cutoff is the earliest of the context's ``as_of`` and any observation
view's ``as_of``, exactly as contract resolution applies it. A fixing counts
as observed only when a matching observation was published by the cutoff.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from ..context import ForwardContext
from ..exceptions import ForwardValidationError


def resolution_cutoff(context: ForwardContext) -> datetime:
    if not isinstance(context, ForwardContext):
        raise ForwardValidationError("Supply a forward context")
    if context.as_of is None:
        raise ForwardValidationError("Resolution needs an explicit as_of cutoff")
    cutoff = context.as_of.value
    for view in (context.observation_context, context.observation_snapshot):
        if view is not None and view.as_of is not None:
            cutoff = min(cutoff, view.as_of)
    return cutoff


def _published(observation) -> datetime | None:
    for name in ("published_at", "available_at", "received_at", "recorded_at", "observed_at"):
        value = getattr(observation, name, None)
        if value is not None:
            return value
    return None


def _matches(fixing, observation) -> bool:
    references = (fixing.reference, *getattr(fixing, "substitutes", ()))
    reference = observation.observable_reference
    ids = {getattr(r, "observable_id", r) for r in references}
    return observation.observation_key == fixing.key and (
        reference in references or getattr(reference, "observable_id", reference) in ids)


def split_fixings(fixings: Iterable, observations: Iterable | None, cutoff: datetime) -> tuple[tuple, tuple]:
    """``(observed, pending)`` fixings; an observation without a value or published after the cutoff is pending."""
    usable = []
    for observation in observations or ():
        published = _published(observation)
        if getattr(observation, "value", None) is None or (published is not None and published > cutoff):
            continue
        usable.append(observation)
    observed, pending = [], []
    for fixing in fixings:
        (observed if any(_matches(fixing, o) for o in usable) else pending).append(fixing)
    return tuple(observed), tuple(pending)


def fixing_date(fixing) -> date | None:
    return getattr(fixing.key, "observation_date", None)


__all__ = ["fixing_date", "resolution_cutoff", "split_fixings"]

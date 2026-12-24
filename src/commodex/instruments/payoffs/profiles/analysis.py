"""Read a profile's shape: breakevens, kinks, extremes and tail behaviour.

Breakevens and kinks are exact on verified linear segments. Beyond the sampled
range only the outermost *verified* slope is extrapolated: a rising final
segment makes the gain unbounded, a curved or unverified one makes the tail
unknown. A range that reaches the driver's natural bound (a price of zero)
closes that tail.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from .types import (
    Breakeven,
    PayoffProfile,
    PayoffProfileError,
    ProfileSegment,
    ProfileSummary,
    SegmentShape,
    TailBehaviour,
    _decimal,
)

__all__ = ["analyse_profile", "breakevens", "kinks"]


def breakevens(profile: PayoffProfile) -> tuple[Breakeven, ...]:
    """Driver values where the payoff crosses zero, exact on verified linear segments."""
    found: list[Breakeven] = []
    for segment in profile.segments:
        left, right = segment.left, segment.right
        if segment.shape is not SegmentShape.LINEAR:
            continue
        if left.value == 0 and right.value != 0 and _was_other_side(found, profile, segment):
            found.append(Breakeven(x=left.x, exact=Fraction(left.x), direction=_direction(right.value)))
        if (left.value < 0 < right.value) or (left.value > 0 > right.value):
            exact = Fraction(left.x) - Fraction(left.value) / segment.slope
            found.append(Breakeven(x=_decimal(exact), exact=exact, direction=_direction(right.value)))
    return tuple(found)


def _direction(value) -> str:
    return "rising" if value > 0 else "falling"


def _was_other_side(found, profile, segment) -> bool:
    """A zero at a point counts once, and only when the payoff actually changes sign there."""
    index = profile.segments.index(segment)
    previous = next((s.left.value for s in reversed(profile.segments[:index])
                     if s.left.value is not None and s.left.value != 0), None)
    if previous is None or any(b.x == segment.left.x for b in found):
        return False
    return (previous < 0) != (segment.right.value < 0)


def kinks(profile: PayoffProfile) -> tuple[Decimal, ...]:
    """Points where two adjacent verified linear segments have different slopes."""
    result = []
    for before, after in zip(profile.segments, profile.segments[1:], strict=False):
        if SegmentShape.LINEAR == before.shape == after.shape and before.slope != after.slope:
            result.append(before.right.x)
    return tuple(result)


def analyse_profile(profile: PayoffProfile) -> ProfileSummary:
    """The profile's shape over its range, and what can be said beyond it."""
    if not profile.points:
        raise PayoffProfileError("An empty profile has no shape")
    resolved = [p for p in profile.points if p.resolved]
    top = max(resolved, key=lambda p: (p.value, -p.x)) if resolved else None
    bottom = min(resolved, key=lambda p: (p.value, p.x)) if resolved else None
    axis = profile.axis
    first = profile.segments[0] if profile.segments else None
    last = profile.segments[-1] if profile.segments else None
    left_tail, left_slope, left_bound = _tail(first, bound=axis.minimum, left=True)
    right_tail, right_slope, right_bound = _tail(last, bound=axis.maximum, left=False)
    complete = profile.is_complete and all(s.shape is not SegmentShape.UNVERIFIED for s in profile.segments)
    known_tails = TailBehaviour.UNKNOWN not in (left_tail, right_tail)
    gain_unbounded = TailBehaviour.RISING in (left_tail, right_tail)
    loss_unbounded = TailBehaviour.FALLING in (left_tail, right_tail)
    no_curves = not any(s.shape in (SegmentShape.CURVED, SegmentShape.JUMP) for s in profile.segments)
    certain = complete and known_tails and no_curves and top is not None
    extremes = [Fraction(top.value), Fraction(bottom.value)] if top is not None else []
    extremes += [v for v in (left_bound, right_bound) if v is not None]  # the tails extended to the driver's bounds
    maximum_gain = _decimal(max(extremes)) if certain and not gain_unbounded else None
    maximum_loss = _decimal(min(min(extremes), Fraction(0))) if certain and not loss_unbounded else None

    def spans(shape):
        return tuple((s.left.x, s.right.x) for s in profile.segments if s.shape is shape)

    return ProfileSummary(
        payoff_id=profile.payoff_id, currency=profile.currency, lower=profile.points[0].x,
        upper=profile.points[-1].x,
        range_maximum=(top.value, top.x) if top else None, range_minimum=(bottom.value, bottom.x) if bottom else None,
        maximum_gain=maximum_gain, maximum_loss=maximum_loss, left_tail=left_tail, right_tail=right_tail,
        left_slope=left_slope, right_slope=right_slope, breakevens=breakevens(profile), kinks=kinks(profile),
        jumps=spans(SegmentShape.JUMP), curved=spans(SegmentShape.CURVED), gaps=spans(SegmentShape.GAP),
        piecewise_linear=profile.is_piecewise_linear,
    )


def _tail(segment: ProfileSegment | None, *, bound, left: bool):
    """``(behaviour moving outwards, slope, value extended to the axis bound)``.

    A tail that reaches the driver's bound is closed. One that stops short of
    it is closed too when its last segment is verified linear: the value at
    the bound is then that slope extended, which counts towards the extremes.
    """
    if segment is None:
        return TailBehaviour.UNKNOWN, None, None
    edge = segment.left if left else segment.right
    linear = segment.shape is SegmentShape.LINEAR
    slope = segment.slope if linear else None
    if bound is not None and (edge.x <= bound if left else edge.x >= bound):
        return TailBehaviour.BOUNDED_BY_AXIS, slope, None
    if not linear:
        return TailBehaviour.UNKNOWN, None, None
    if bound is not None:
        return TailBehaviour.BOUNDED_BY_AXIS, slope, segment.value_at(edge.x) + slope * (Fraction(bound) - Fraction(edge.x))
    if slope == 0:
        return TailBehaviour.FLAT, slope, None
    rising = slope > 0 if not left else slope < 0  # outwards to the left the value follows the negative slope
    return (TailBehaviour.RISING if rising else TailBehaviour.FALLING), slope, None

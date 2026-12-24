"""Combine and compare profiles on a shared driver, e.g. an exposure and its hedge.

Profiles are added on the union of their points. A point one profile did not
sample is taken from that profile's verified linear segment, which is exact;
if it falls in a curved, jumping or unresolved stretch the combined point is
left unresolved rather than estimated. Profiles must share the driver and the
currency.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

from .types import (
    PayoffProfile,
    PayoffProfileError,
    PointStatus,
    ProfilePoint,
    ProfileSegment,
    SegmentShape,
    _decimal,
    _exact,
)

__all__ = ["combine_profiles", "hedged_profile", "profile_difference", "scale_profile"]


def scale_profile(profile: PayoffProfile, factor, *, payoff_id: str | None = None) -> PayoffProfile:
    """``profile`` multiplied by an exact factor (a position size or a sold position, ``-1``)."""
    weight = _exact(factor, "factor")
    points = tuple(p if p.value is None else ProfilePoint(x=p.x, value=p.value * weight, status=p.status,
                                                          missing=p.missing) for p in profile.points)
    return _rebuild(profile, points, payoff_id or f"{weight}*{profile.payoff_id}",
                    [s.shape for s in profile.segments])


def combine_profiles(profiles: Sequence[PayoffProfile], weights: Iterable | None = None, *,
                     payoff_id: str = "combined") -> PayoffProfile:
    """The weighted sum of profiles sharing a driver and currency."""
    profiles = tuple(profiles)
    if not profiles:
        raise PayoffProfileError("Combine at least one profile")
    factors = tuple(_exact(w, "weight") for w in weights) if weights is not None else (Decimal(1),) * len(profiles)
    if len(factors) != len(profiles):
        raise PayoffProfileError("Give one weight per profile")
    keys = {p.axis.key for p in profiles}
    if len(keys) > 1:
        raise PayoffProfileError(f"Profiles drive different inputs ({', '.join(sorted(keys))})")
    currencies = {p.currency for p in profiles if p.currency is not None}
    if len(currencies) > 1:
        raise PayoffProfileError(f"Profiles are in different currencies ({', '.join(sorted(currencies))})")
    low = max(p.points[0].x for p in profiles)
    high = min(p.points[-1].x for p in profiles)
    if low >= high:
        raise PayoffProfileError("The profiles' ranges do not overlap")
    xs = sorted({pt.x for p in profiles for pt in p.points if low <= pt.x <= high})
    points = []
    for x in xs:
        total, status, missing = Fraction(0), PointStatus.RESOLVED, set()
        for profile, factor in zip(profiles, factors, strict=True):
            value, point_status, point_missing = _value(profile, x)
            if value is None:
                status = point_status if status is PointStatus.RESOLVED else status
                missing.update(point_missing)
            else:
                total += value * Fraction(factor)
        resolved = status is PointStatus.RESOLVED
        points.append(ProfilePoint(x=x, value=_decimal(total) if resolved else None, status=status,
                                   missing=tuple(sorted(missing))))
    shapes = [_combined_shape(profiles, a.x, b.x, a, b) for a, b in pairwise(points)]
    base = profiles[0]
    return _rebuild(base, tuple(points), payoff_id, shapes,
                    breakpoints=tuple(sorted({b for p in profiles for b in p.breakpoints if low <= b <= high})),
                    evaluations=sum(p.evaluations for p in profiles),
                    held=tuple(sorted({h for p in profiles for h in p.held_inputs})))


def profile_difference(first: PayoffProfile, second: PayoffProfile, *, payoff_id: str | None = None) -> PayoffProfile:
    """``first - second`` on the shared range."""
    return combine_profiles((first, second), (1, -1), payoff_id=payoff_id or f"{first.payoff_id}-{second.payoff_id}")


def hedged_profile(exposure: PayoffProfile, hedge: PayoffProfile, *, hedge_ratio=1,
                   payoff_id: str | None = None) -> PayoffProfile:
    """An exposure plus ``hedge_ratio`` times its hedge (both from the holder's side)."""
    return combine_profiles((exposure, hedge), (1, hedge_ratio),
                            payoff_id=payoff_id or f"{exposure.payoff_id}+hedge")


def _value(profile: PayoffProfile, x: Decimal):
    point = profile.point_at(x)
    if point is not None:
        return (Fraction(point.value), point.status, point.missing) if point.resolved else \
            (None, point.status, point.missing)
    for segment in profile.segments:
        if segment.left.x < x < segment.right.x:
            if segment.shape is SegmentShape.LINEAR:
                return segment.value_at(x), PointStatus.RESOLVED, ()
            missing = tuple(sorted(set(segment.left.missing) | set(segment.right.missing)))
            return None, PointStatus.UNRESOLVED, missing
    raise PayoffProfileError(f"{x} is outside {profile.payoff_id}")


def _combined_shape(profiles, a: Decimal, b: Decimal, left: ProfilePoint, right: ProfilePoint) -> SegmentShape:
    if not (left.resolved and right.resolved):
        return SegmentShape.GAP
    shapes = set()
    for profile in profiles:
        for segment in profile.segments:
            if segment.left.x <= a and b <= segment.right.x:
                shapes.add(segment.shape)
                break
    for shape in (SegmentShape.GAP, SegmentShape.JUMP, SegmentShape.CURVED, SegmentShape.UNVERIFIED):
        if shape in shapes:
            return shape
    return SegmentShape.LINEAR


def _rebuild(base: PayoffProfile, points, payoff_id, shapes, *, breakpoints=None, evaluations=None,
             held=None) -> PayoffProfile:
    segments = tuple(ProfileSegment(left=l, right=r, shape=shape)
                     for (l, r), shape in zip(pairwise(points), shapes, strict=True))
    return PayoffProfile(payoff_id=payoff_id, axis=base.axis, currency=base.currency, points=points,
                         segments=segments, breakpoints=base.breakpoints if breakpoints is None else breakpoints,
                         evaluations=base.evaluations if evaluations is None else evaluations,
                         held_inputs=base.held_inputs if held is None else held, notes=base.notes)

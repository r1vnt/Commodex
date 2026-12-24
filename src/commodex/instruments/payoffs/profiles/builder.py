"""Build payoff profiles by evaluating a payoff through the shared engine.

Every point is an ordinary scenario evaluation: the driver takes the point's
value, every other input comes from ``held`` (or stays missing), and the
existing :class:`~..PayoffEngine` produces the result. Nothing is
interpolated into a point; a point the engine cannot resolve stays unresolved.

Each segment between neighbouring points is then checked by evaluating its
midpoint. A midpoint on the chord verifies the segment as linear (so the
profile is exact there); otherwise the segment is split and checked again, up
to ``max_depth`` times. A stretch left between two verified lines is then
tested for a hidden kink: where the two lines meet is evaluated, and if the
payoff lies on both lines there (and at the midpoints either side), that
level becomes an exact point, so strikes the payoff does not expose are still
found exactly. What remains is classified as a jump (the midpoint equals one
endpoint: a step) or a curve.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

from ..results.monetary import MonetaryResultComponent
from ..results.scalar import ScalarResultComponent
from ..results.types import SignConvention
from .grids import breakpoints_of, profile_grid
from .types import (
    PayoffProfile,
    PayoffProfileError,
    PointStatus,
    ProfileAxis,
    ProfilePoint,
    ProfileSegment,
    SegmentShape,
    _exact,
)

__all__ = ["build_profile", "evaluate_points"]

_RECEIVED = {SignConvention.RECEIVE_POSITIVE, SignConvention.PAY_NEGATIVE, SignConvention.HOLDER_PERSPECTIVE}


def build_profile(payoff, *, lower, upper, axis: ProfileAxis | str | None = None, steps: int = 20,
                  values: Iterable = (), breakpoints: Iterable | None = None, held: Mapping | None = None,
                  engine=None, verify: bool = True, max_depth: int = 8, max_evaluations: int = 2000,
                  unsigned: str = "reject") -> PayoffProfile:
    """The profile of ``payoff`` as its driver runs from ``lower`` to ``upper``.

    ``axis`` defaults to the payoff's ``reference_price_key``. ``breakpoints``
    defaults to the levels found on the payoff (:func:`~.grids.breakpoints_of`);
    pass ``()`` to sample the even grid only. ``held`` supplies every other
    observation the payoff needs. ``unsigned="as_received"`` reads unsigned
    magnitudes as amounts received by the holder; by default such points are
    marked as ambiguous rather than guessed.
    """
    axis = _axis(payoff, axis)
    held = dict(held or {})
    if axis.key in held:
        raise PayoffProfileError(f"{axis.key} is the profile driver and cannot also be held")
    if unsigned not in ("reject", "as_received"):
        raise PayoffProfileError("unsigned is 'reject' or 'as_received'")
    found = breakpoints_of(payoff) if breakpoints is None else tuple(_exact(b, "breakpoint") for b in breakpoints)
    grid = profile_grid(axis, lower, upper, steps=steps, breakpoints=found, values=values)
    if len(grid) > max_evaluations:
        raise PayoffProfileError(f"The grid has {len(grid)} points, above max_evaluations={max_evaluations}")
    engine = engine or _engine()
    evaluate = _Evaluator(payoff, axis, held, engine, unsigned)
    points = dict(zip(grid, evaluate(grid), strict=True))
    currencies = evaluate.currencies
    shapes: dict[tuple[Decimal, Decimal], SegmentShape] = {}
    pending = [(a, b, 0) for a, b in pairwise(grid)]
    budget = max_evaluations - len(grid)
    while pending:
        a, b, depth = pending.pop()
        left, right = points[a], points[b]
        if not (left.resolved and right.resolved):
            shapes[(a, b)] = SegmentShape.GAP
            continue
        if not verify:
            shapes[(a, b)] = SegmentShape.UNVERIFIED
            continue
        if budget <= 0:
            shapes[(a, b)] = SegmentShape.UNVERIFIED
            continue
        middle = (a + b) / 2
        if middle in (a, b):  # no representable midpoint left
            shapes[(a, b)] = _classify(left, right, None)
            continue
        (point,) = evaluate((middle,))
        budget -= 1
        if not point.resolved:
            points[middle] = point
            shapes[(a, middle)] = shapes[(middle, b)] = SegmentShape.GAP
            continue
        chord = Fraction(left.value) + (Fraction(right.value) - Fraction(left.value)) / 2
        if Fraction(point.value) == chord:
            shapes[(a, b)] = SegmentShape.LINEAR
            continue
        if depth + 1 >= max_depth:
            shapes[(a, b)] = _classify(left, right, point)
            continue
        points[middle] = point
        pending += [(a, middle, depth + 1), (middle, b, depth + 1)]
    if verify:
        budget -= _resolve_hidden_kinks(points, shapes, evaluate, budget)
    ordered = tuple(points[x] for x in sorted(points))
    segments = tuple(ProfileSegment(left=l, right=r, shape=shapes[(l.x, r.x)])
                     for l, r in pairwise(ordered))
    if len(currencies) > 1:
        raise PayoffProfileError(f"The payoff pays in several currencies ({', '.join(sorted(currencies))}); "
                                 "profile each currency leg separately")
    notes = []
    if any(s.shape is SegmentShape.UNVERIFIED for s in segments) and verify:
        notes.append("the evaluation budget ran out before every segment was verified")
    return PayoffProfile(payoff_id=str(getattr(payoff, "payoff_id", type(payoff).__name__)), axis=axis,
                         currency=next(iter(currencies), None), points=ordered, segments=segments,
                         breakpoints=tuple(b for b in found if grid[0] <= b <= grid[-1]),
                         evaluations=evaluate.count, held_inputs=tuple(sorted(held)), notes=tuple(notes))


def evaluate_points(payoff, xs: Iterable, *, axis: ProfileAxis | str | None = None, held: Mapping | None = None,
                    engine=None, unsigned: str = "reject") -> tuple[ProfilePoint, ...]:
    """The payoff at each driver value in ``xs``, without building segments."""
    axis = _axis(payoff, axis)
    values = tuple(_exact(x, "x") for x in xs)
    for value in values:
        axis.check(value)
    return _Evaluator(payoff, axis, dict(held or {}), engine or _engine(), unsigned)(values)


def _axis(payoff, axis) -> ProfileAxis:
    if isinstance(axis, ProfileAxis):
        return axis
    key = axis or getattr(payoff, "reference_price_key", None)
    if not key:
        raise PayoffProfileError("Name the observation the profile drives (axis=...); the payoff has no "
                                 "reference_price_key")
    return ProfileAxis(key=key)


def _engine():
    from .. import PayoffEngine

    return PayoffEngine()


def _line(left: ProfilePoint, right: ProfilePoint) -> tuple[Fraction, Fraction]:
    """``(slope, intercept)`` of the chord through two resolved points."""
    slope = (Fraction(right.value) - Fraction(left.value)) / (Fraction(right.x) - Fraction(left.x))
    return slope, Fraction(left.value) - slope * Fraction(left.x)


def _resolve_hidden_kinks(points, shapes, evaluate, budget) -> int:
    """Replace a curved or jumping stretch between two verified lines by their exact meeting point.

    Returns the evaluations used. A meeting point that is not a terminating
    decimal, lies outside the stretch, or is not confirmed by evaluation is
    left alone.
    """
    used = 0
    xs = sorted(points)
    for i in range(1, len(xs) - 2):
        a, b = xs[i], xs[i + 1]
        if shapes.get((a, b)) not in (SegmentShape.CURVED, SegmentShape.JUMP) or budget - used < 3:
            continue
        before, after = (xs[i - 1], a), (b, xs[i + 2])
        if shapes.get(before) is not SegmentShape.LINEAR or shapes.get(after) is not SegmentShape.LINEAR:
            continue
        (m1, c1), (m2, c2) = _line(points[before[0]], points[a]), _line(points[b], points[after[1]])
        if m1 == m2:
            continue
        meet = (c2 - c1) / (m1 - m2)
        if not Fraction(a) < meet < Fraction(b) or _terminating(meet) is None:
            continue
        kink = _terminating(meet)
        left_mid, right_mid = (a + kink) / 2, (kink + b) / 2
        found = evaluate((kink, left_mid, right_mid))
        used += 3
        expected = (m1 * meet + c1, m1 * Fraction(left_mid) + c1, m2 * Fraction(right_mid) + c2)
        if all(p.resolved and Fraction(p.value) == e for p, e in zip(found, expected, strict=True)):
            points[kink] = found[0]
            del shapes[(a, b)]
            shapes[(a, kink)] = shapes[(kink, b)] = SegmentShape.LINEAR
    return used


def _terminating(value: Fraction) -> Decimal | None:
    """``value`` as an exact Decimal, or None when its decimal expansion does not terminate."""
    denominator = value.denominator
    for factor in (2, 5):
        while denominator % factor == 0:
            denominator //= factor
    return Decimal(value.numerator) / Decimal(value.denominator) if denominator == 1 else None


def _classify(left: ProfilePoint, right: ProfilePoint, middle: ProfilePoint | None) -> SegmentShape:
    if middle is None:
        return SegmentShape.JUMP if left.value != right.value else SegmentShape.LINEAR
    return SegmentShape.JUMP if middle.value in (left.value, right.value) else SegmentShape.CURVED


class _Evaluator:
    def __init__(self, payoff, axis, held, engine, unsigned):
        self.payoff, self.axis, self.held, self.engine, self.unsigned = payoff, axis, held, engine, unsigned
        self.count = 0
        self.currencies: set[str] = set()

    def __call__(self, xs) -> tuple[ProfilePoint, ...]:
        scenarios = [{**self.held, self.axis.key: x} for x in xs]
        self.count += len(scenarios)
        results = self.engine.evaluate_scenarios(self.payoff, scenarios)
        return tuple(self._point(x, result) for x, result in zip(xs, results, strict=True))

    def _point(self, x, result) -> ProfilePoint:
        if not result.is_complete:
            missing = tuple(sorted({r.input_name for r in result.outstanding_requirements}))
            return ProfilePoint(x=x, value=None, status=PointStatus.UNRESOLVED, missing=missing)
        total, found = Decimal(0), False
        for component in result.components:
            if isinstance(component, MonetaryResultComponent):
                amount = component.amount
                self.currencies.add(component.currency)
            elif isinstance(component, ScalarResultComponent):
                amount = component.value
            else:
                continue
            sign = component.sign_convention
            if sign is SignConvention.WRITER_PERSPECTIVE:
                amount = -amount
            elif sign is SignConvention.UNSIGNED_MAGNITUDE and self.unsigned == "reject" or sign not in _RECEIVED and sign is not SignConvention.UNSIGNED_MAGNITUDE:
                return ProfilePoint(x=x, value=None, status=PointStatus.AMBIGUOUS_SIGN)
            total += amount
            found = True
        if not found:
            return ProfilePoint(x=x, value=None, status=PointStatus.NON_MONETARY)
        return ProfilePoint(x=x, value=total, status=PointStatus.RESOLVED)

"""Records describing a payoff profile: a payoff's value across one or two drivers.

A profile is contractual description, not valuation: each point is the exact
payoff the existing evaluation engine produces when the driver takes that
value and every other input is held as supplied. No probability, discounting
or market model is involved.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from ..exceptions import PayoffError

__all__ = [
    "Breakeven",
    "PayoffProfile",
    "PayoffProfileError",
    "PointStatus",
    "ProfileAxis",
    "ProfilePoint",
    "ProfileSegment",
    "ProfileSummary",
    "SegmentShape",
    "TailBehaviour",
]


class PayoffProfileError(PayoffError):
    """A profile cannot be built or combined as requested."""


class PointStatus(StrEnum):
    RESOLVED = "resolved"  # a complete monetary value
    UNRESOLVED = "unresolved"  # the engine needs inputs the profile does not supply
    NON_MONETARY = "non_monetary"  # complete, but only physical or quantity outcomes
    AMBIGUOUS_SIGN = "ambiguous_sign"  # unsigned magnitudes without a stated perspective


class SegmentShape(StrEnum):
    LINEAR = "linear"  # verified: the midpoint lies on the chord
    CURVED = "curved"  # the payoff bends inside the segment
    JUMP = "jump"  # a discontinuity lies inside the segment
    UNVERIFIED = "unverified"  # the evaluation budget ran out before checking
    GAP = "gap"  # an endpoint is not resolved


class TailBehaviour(StrEnum):
    """How the value moves beyond the sampled range, moving outwards from it."""

    FLAT = "flat"
    RISING = "rising"
    FALLING = "falling"
    BOUNDED_BY_AXIS = "bounded_by_axis"  # the driver cannot go further (e.g. a price of zero)
    UNKNOWN = "unknown"


def _exact(value, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        raise PayoffProfileError(f"{name} must be exact (int, Decimal or str), not {type(value).__name__}")
    result = Decimal(value)
    if not result.is_finite():
        raise PayoffProfileError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileAxis:
    """The driver a profile varies, e.g. the settlement price.

    ``key`` is the observation the payoff reads. ``minimum``/``maximum`` are
    the driver's natural bounds (prices default to a minimum of zero; pass
    ``minimum=None`` where negative values are valid, as in power markets).
    """

    key: str
    unit: str | None = None
    label: str | None = None
    minimum: Decimal | None = Decimal(0)
    maximum: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key.strip():
            raise PayoffProfileError("A profile axis needs the observation key it drives")
        for name in ("minimum", "maximum"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _exact(getattr(self, name), name))
        if self.minimum is not None and self.maximum is not None and self.minimum >= self.maximum:
            raise PayoffProfileError("The axis minimum must be below its maximum")

    def check(self, value: Decimal) -> None:
        if self.minimum is not None and value < self.minimum:
            raise PayoffProfileError(f"{value} is below the {self.key} minimum {self.minimum}")
        if self.maximum is not None and value > self.maximum:
            raise PayoffProfileError(f"{value} is above the {self.key} maximum {self.maximum}")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfilePoint:
    x: Decimal
    value: Decimal | None
    status: PointStatus
    missing: tuple[str, ...] = ()  # inputs the engine reported as outstanding

    @property
    def resolved(self) -> bool:
        return self.status is PointStatus.RESOLVED


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileSegment:
    left: ProfilePoint
    right: ProfilePoint
    shape: SegmentShape

    @property
    def slope(self) -> Fraction | None:
        """Exact change in value per unit of the driver (linear segments only)."""
        if self.shape is not SegmentShape.LINEAR:
            return None
        return Fraction(self.right.value - self.left.value) / Fraction(self.right.x - self.left.x)

    def value_at(self, x: Decimal) -> Fraction:
        if self.shape is not SegmentShape.LINEAR or not self.left.x <= x <= self.right.x:
            raise PayoffProfileError(f"{x} is not inside a verified linear segment")
        return Fraction(self.left.value) + self.slope * (Fraction(x) - Fraction(self.left.x))


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffProfile:
    """A payoff's value at ordered driver values, with each segment's verified shape."""

    payoff_id: str
    axis: ProfileAxis
    currency: str | None
    points: tuple[ProfilePoint, ...]
    segments: tuple[ProfileSegment, ...]
    breakpoints: tuple[Decimal, ...] = ()  # contractual levels found on the payoff and sampled exactly
    evaluations: int = 0
    held_inputs: tuple[str, ...] = ()  # other observation keys held fixed
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        xs = [p.x for p in self.points]
        if xs != sorted(set(xs)):
            raise PayoffProfileError("Profile points must be strictly increasing in the driver")
        if len(self.segments) != max(len(self.points) - 1, 0):
            raise PayoffProfileError("A profile has one segment between each pair of points")

    @property
    def xs(self) -> tuple[Decimal, ...]:
        return tuple(p.x for p in self.points)

    @property
    def values(self) -> tuple[Decimal | None, ...]:
        return tuple(p.value for p in self.points)

    @property
    def is_complete(self) -> bool:
        return all(p.resolved for p in self.points)

    @property
    def is_piecewise_linear(self) -> bool:
        """Every segment verified linear: the profile is then exact between its points."""
        return bool(self.segments) and all(s.shape is SegmentShape.LINEAR for s in self.segments)

    def point_at(self, x) -> ProfilePoint | None:
        target = Decimal(x)
        return next((p for p in self.points if p.x == target), None)

    def value_at(self, x) -> Decimal:
        """The exact value at ``x``: a sampled point, or a verified linear segment containing it."""
        target = _exact(x, "x")
        point = self.point_at(target)
        if point is not None:
            if not point.resolved:
                raise PayoffProfileError(f"The payoff is {point.status.value} at {target}")
            return point.value
        for segment in self.segments:
            if segment.left.x < target < segment.right.x:
                return _decimal(segment.value_at(target))
        raise PayoffProfileError(f"{target} is outside the profile's range")


@dataclass(frozen=True, slots=True, kw_only=True)
class Breakeven:
    """A driver value at which the payoff crosses zero."""

    x: Decimal
    exact: Fraction
    direction: str  # "rising" (loss to gain as the driver increases) or "falling"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProfileSummary:
    """The shape of a profile over its range, with tails extrapolated only from verified slopes."""

    payoff_id: str
    currency: str | None
    lower: Decimal
    upper: Decimal
    range_maximum: tuple[Decimal, Decimal] | None  # (value, x) within the sampled range
    range_minimum: tuple[Decimal, Decimal] | None
    maximum_gain: Decimal | None  # None when unbounded or unknown; see the tails
    maximum_loss: Decimal | None  # a negative value, or zero; None when unbounded or unknown
    left_tail: TailBehaviour
    right_tail: TailBehaviour
    left_slope: Fraction | None
    right_slope: Fraction | None
    breakevens: tuple[Breakeven, ...]
    kinks: tuple[Decimal, ...]  # driver values where a verified slope changes
    jumps: tuple[tuple[Decimal, Decimal], ...]  # intervals containing a discontinuity
    curved: tuple[tuple[Decimal, Decimal], ...]  # intervals where the payoff bends
    gaps: tuple[tuple[Decimal, Decimal], ...]  # intervals touching an unresolved point
    piecewise_linear: bool

    @property
    def unbounded_gain(self) -> bool:
        """The value keeps rising beyond the range (tails are described moving outwards)."""
        return TailBehaviour.RISING in (self.left_tail, self.right_tail)

    @property
    def unbounded_loss(self) -> bool:
        return TailBehaviour.FALLING in (self.left_tail, self.right_tail)


def _decimal(value: Fraction) -> Decimal:
    """A Fraction as Decimal: exact when it terminates, else at 28 significant digits."""
    return Decimal(value.numerator) / Decimal(value.denominator)

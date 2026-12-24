"""Two-driver payoff surfaces, e.g. a spread option against both of its legs.

A surface is a plain grid of engine evaluations with explicit axes and a
missing-value mask; no smoothing or interpolation is applied. A one-driver
cut through it at a fixed value of the other driver is a full profile, built
(and verified) by :func:`~.builder.build_profile`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from .builder import _axis, _engine, _Evaluator, build_profile
from .types import PayoffProfile, PayoffProfileError, PointStatus, ProfileAxis, _exact

__all__ = ["PayoffSurface", "build_surface", "surface_section"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffSurface:
    """``values[i][j]`` is the payoff at ``x_values[i]`` and ``y_values[j]``; ``None`` where unresolved."""

    payoff_id: str
    x_axis: ProfileAxis
    y_axis: ProfileAxis
    x_values: tuple[Decimal, ...]
    y_values: tuple[Decimal, ...]
    values: tuple[tuple[Decimal | None, ...], ...]
    statuses: tuple[tuple[PointStatus, ...], ...]
    currency: str | None
    held_inputs: tuple[str, ...] = ()

    @property
    def mask(self) -> tuple[tuple[bool, ...], ...]:
        """True where the value is missing."""
        return tuple(tuple(v is None for v in row) for row in self.values)

    @property
    def is_complete(self) -> bool:
        return not any(any(row) for row in self.mask)

    def value(self, x, y) -> Decimal | None:
        try:
            return self.values[self.x_values.index(Decimal(x))][self.y_values.index(Decimal(y))]
        except ValueError as error:
            raise PayoffProfileError(f"({x}, {y}) is not a surface point") from error

    def extremes(self) -> tuple[tuple[Decimal, Decimal, Decimal], tuple[Decimal, Decimal, Decimal]] | None:
        """``((max value, x, y), (min value, x, y))`` over the resolved points, ties to the lowest drivers."""
        found = [(v, x, y) for x, row in zip(self.x_values, self.values, strict=True)
                 for y, v in zip(self.y_values, row, strict=True) if v is not None]
        if not found:
            return None
        return max(found, key=lambda t: (t[0], -t[1], -t[2])), min(found, key=lambda t: (t[0], t[1], t[2]))

    def to_rows(self) -> tuple[dict, ...]:
        return tuple({self.x_axis.key: x, self.y_axis.key: y, "value": v, "status": s.value}
                     for x, row, srow in zip(self.x_values, self.values, self.statuses, strict=True)
                     for y, v, s in zip(self.y_values, row, srow, strict=True))


def build_surface(payoff, *, x_axis: ProfileAxis | str, y_axis: ProfileAxis | str, x_values: Iterable,
                  y_values: Iterable, held: Mapping | None = None, engine=None, unsigned: str = "reject",
                  max_evaluations: int = 10_000) -> PayoffSurface:
    """The payoff on the grid ``x_values`` × ``y_values``."""
    xa, ya = _axis(payoff, x_axis), _axis(payoff, y_axis)
    if xa.key == ya.key:
        raise PayoffProfileError("A surface needs two different drivers")
    xs = tuple(sorted({_exact(v, "x") for v in x_values}))
    ys = tuple(sorted({_exact(v, "y") for v in y_values}))
    if not xs or not ys:
        raise PayoffProfileError("Give values for both drivers")
    if len(xs) * len(ys) > max_evaluations:
        raise PayoffProfileError(f"{len(xs) * len(ys)} points exceed max_evaluations={max_evaluations}")
    for value in xs:
        xa.check(value)
    for value in ys:
        ya.check(value)
    base = dict(held or {})
    if {xa.key, ya.key} & set(base):
        raise PayoffProfileError("A driver cannot also be held")
    engine = engine or _engine()
    rows, currencies = [], set()
    for y in ys:  # evaluate one column per y, varying x
        evaluate = _Evaluator(payoff, xa, {**base, ya.key: y}, engine, unsigned)
        column = evaluate(xs)
        currencies |= evaluate.currencies
        rows.append(column)
    if len(currencies) > 1:
        raise PayoffProfileError(f"The payoff pays in several currencies ({', '.join(sorted(currencies))})")
    values = tuple(tuple(rows[j][i].value for j in range(len(ys))) for i in range(len(xs)))
    status = tuple(tuple(rows[j][i].status for j in range(len(ys))) for i in range(len(xs)))
    return PayoffSurface(payoff_id=str(getattr(payoff, "payoff_id", type(payoff).__name__)), x_axis=xa, y_axis=ya,
                         x_values=xs, y_values=ys, values=values, statuses=status,
                         currency=next(iter(currencies), None), held_inputs=tuple(sorted(base)))


def surface_section(payoff, *, vary: ProfileAxis | str, fix: str, at, lower, upper, held: Mapping | None = None,
                    **options) -> PayoffProfile:
    """A verified one-driver profile through a surface, holding ``fix`` at ``at``."""
    return build_profile(payoff, axis=vary, lower=lower, upper=upper, held={**(held or {}), fix: _exact(at, "at")},
                         **options)


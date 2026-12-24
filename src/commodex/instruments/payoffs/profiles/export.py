"""Profiles as rows, series and arrays for tables and charts.

Values stay Decimal unless a float array is asked for explicitly; missing
points stay missing (``None`` in rows and series, a mask with arrays).
"""

from __future__ import annotations

from decimal import Decimal

from .analysis import analyse_profile
from .types import PayoffProfile, ProfileSummary

__all__ = ["profile_series", "profile_to_numpy", "profile_to_rows", "summary_to_dict"]


def profile_to_rows(profile: PayoffProfile) -> tuple[dict, ...]:
    """One row per point: driver value, payoff, status and any missing inputs."""
    return tuple({profile.axis.key: p.x, "value": p.value, "status": p.status.value,
                  "currency": profile.currency, "missing": p.missing} for p in profile.points)


def profile_series(profile: PayoffProfile) -> tuple[tuple[Decimal, ...], tuple[Decimal | None, ...]]:
    """``(xs, values)`` for plotting; ``None`` marks unresolved points."""
    return profile.xs, profile.values


def profile_to_numpy(profile: PayoffProfile, *, as_float: bool = False):
    """``(xs, values, mask)`` arrays (NumPy optional): Decimal objects unless ``as_float``."""
    try:
        import numpy as np
    except ImportError as error:  # pragma: no cover - optional dependency
        raise ImportError("profile_to_numpy needs NumPy; install commodex[numerical]") from error
    dtype = float if as_float else object
    mask = np.array([v is None for v in profile.values], dtype=bool)
    xs = np.array([float(x) if as_float else x for x in profile.xs], dtype=dtype)
    values = np.array([(float(v) if as_float else v) if v is not None else (np.nan if as_float else None)
                       for v in profile.values], dtype=dtype)
    return xs, values, mask


def summary_to_dict(summary: ProfileSummary | PayoffProfile) -> dict:
    """A plain mapping of a profile summary (a profile is analysed first)."""
    if isinstance(summary, PayoffProfile):
        summary = analyse_profile(summary)
    return {
        "payoff_id": summary.payoff_id, "currency": summary.currency, "lower": summary.lower,
        "upper": summary.upper, "maximum_gain": summary.maximum_gain, "maximum_loss": summary.maximum_loss,
        "unbounded_gain": summary.unbounded_gain, "unbounded_loss": summary.unbounded_loss,
        "left_tail": summary.left_tail.value, "right_tail": summary.right_tail.value,
        "breakevens": tuple(b.x for b in summary.breakevens), "kinks": summary.kinks, "jumps": summary.jumps,
        "curved": summary.curved, "gaps": summary.gaps, "piecewise_linear": summary.piecewise_linear,
    }

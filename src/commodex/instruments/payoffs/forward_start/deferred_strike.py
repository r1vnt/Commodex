"""Deferred-strike option specialisation ``K = S_{T_0} + delta`` or ``alpha * S_{T_0} + delta`` (Section 16.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ForwardStartOptionPayoff, StrikeDeterminationRule

__all__ = ("DeferredStrikeOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class DeferredStrikeOptionPayoff(ForwardStartOptionPayoff):
    """Forward-start option whose strike is set on a deferred fixing date via an affine/additive rule."""

    strike_rule: StrikeDeterminationRule = StrikeDeterminationRule.AFFINE

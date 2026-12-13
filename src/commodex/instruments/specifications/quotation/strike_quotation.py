"""Resolve strike grids independently of premium and executable outright grids."""

from dataclasses import replace

from .enums import TickPurpose
from .tick_size import get_tick_size
from .tick_tables import TickContext


def get_strike_tick(grid, strike, *, context=None):
    context = replace(context or TickContext(), purpose=TickPurpose.STRIKE)
    return get_tick_size(grid, strike, context=context)

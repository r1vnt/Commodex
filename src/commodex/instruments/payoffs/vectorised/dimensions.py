"""Semantic axes are independent even when they have identical lengths."""
from enum import StrEnum


class Axis(StrEnum):
    SCENARIO = "scenario"
    TIME = "time"
    UNDERLYING = "underlying"
    LEG = "leg"
    INSTRUMENT = "instrument"


def dimensions(axes):
    result = tuple(map(Axis, (axes,) if isinstance(axes, str) else axes))
    if len(set(result)) != len(result):
        raise ValueError("Duplicate payoff axis")
    return result

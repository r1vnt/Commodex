"""Unit spellings shared by every instrument family.

Turns a supplied unit spelling into its canonical form. Units are
case-sensitive once canonical (``MWh`` is not ``mwh``), so an unknown
spelling is returned stripped but otherwise unchanged rather than guessed.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

__all__ = ["UNIT_ALIASES", "normalise_unit"]

# Spelling → canonical unit. Keys are compared case-insensitively; canonical values keep their case.
UNIT_ALIASES: Mapping[str, str] = MappingProxyType({
    "barrel": "bbl", "barrels": "bbl", "bbls": "bbl", "bbl": "bbl",
    "bushel": "bu", "bushels": "bu", "bu": "bu",
    "tonne": "t", "tonnes": "t", "metric ton": "t", "metric tons": "t", "mt": "t", "t": "t",
    "gallon": "gal", "gallons": "gal", "gal": "gal",
    "pound": "lb", "pounds": "lb", "lbs": "lb", "lb": "lb",
    "troy ounce": "ozt", "troy ounces": "ozt", "toz": "ozt", "ozt": "ozt",
    "mmbtu": "MMBtu", "megawatt hour": "MWh", "megawatt hours": "MWh", "mwh": "MWh",
    "therm": "thm", "therms": "thm",
})


def normalise_unit(unit: str, *, error: type[Exception] = ValueError) -> str:
    """The canonical spelling of ``unit``; an unknown spelling is returned stripped but otherwise unchanged."""
    if not isinstance(unit, str) or not unit.strip():
        raise error("A unit is a non-empty string")
    text = " ".join(unit.split())
    return UNIT_ALIASES.get(text.lower(), text)

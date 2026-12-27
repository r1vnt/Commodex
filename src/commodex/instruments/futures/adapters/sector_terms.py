"""Sector terms from records: JSON values converted by the sector class's own field types.

A ``futures_contract`` record that names a sector is wrapped in that
sector's class, with ``sector_terms`` converted field by field from the
class's type annotations (Decimals and dates from strings, enums from their
values, references from ids, nested records from objects). The sector
class then applies its own rules, exactly as when it is built in code; a
term it does not declare is refused.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

from ...base.support.terms import TermConverter
from ..base import FuturesInstrument, FuturesProduct
from ..exceptions import FuturesValidationError
from ..registry import sector_class

__all__ = ["convert_term", "sector_contract"]


def _product(value):
    from .product_definitions import product

    return product(value)


_CONVERTER = TermConverter(FuturesValidationError, {FuturesProduct: _product})


def convert_term(hint, value):
    """``value`` (decoded JSON) as an instance of the annotated type ``hint``."""
    return _CONVERTER.convert(hint, value)


def sector_contract(name: str, contract: FuturesInstrument, terms: Mapping | None = None):
    """``contract`` wrapped in the sector class registered as ``name``, with its converted terms."""
    cls = sector_class(name)
    terms = dict(terms or {})
    if "contract" in terms:
        raise FuturesValidationError("sector_terms cannot replace the contract")
    if not dataclasses.is_dataclass(cls):
        raise FuturesValidationError(f"Sector {name!r} is not a record class")
    names = {f.name for f in dataclasses.fields(cls) if f.init} - {"contract"}
    unknown = sorted(set(terms) - names)
    if unknown:
        raise FuturesValidationError(f"Sector {name!r} has no terms {unknown}")
    return _CONVERTER.record(cls, terms, exclude=frozenset({"contract"}), given={"contract": contract})

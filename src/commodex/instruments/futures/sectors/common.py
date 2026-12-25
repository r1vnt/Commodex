"""Shared building blocks for sector contracts.

A sector class wraps one generic :class:`FuturesInstrument` and adds only the
terms its sector needs, in the same way ``CommodityForward`` wraps a generic
forward. Every value is configuration supplied by the user: no grade list,
density, heat content, crop year or peak definition is built in.

This module holds :class:`SectorContract`, the wrapper base, with checks
that the wrapped contract can carry the sector's terms. The sector-neutral
physical terms (quality limits, stated physical factors, unit eligibility)
live in :mod:`commodex.instruments.base.support.physical`, shared with
every family; they are re-exported here, with conversion errors raised as
futures errors.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from ...base.support import physical as _physical
from ...base.support.physical import (
    ConvertedQuantity,
    Measurement,
    PhysicalFactor,
    QualityCheck,
    QualityLimit,
    QualityResult,
    QualityStatus,
    UnitEligibility,
    UnitLot,
    UnitLotCheck,
    check_quality,
)
from ..base import FuturesInstrument
from ..enums import FinalPriceSource
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesContractError,
    InvalidFuturesQuantityError,
)
from ..types import exact_decimal

__all__ = [
    "ConvertedQuantity",
    "Measurement",
    "PhysicalFactor",
    "QualityCheck",
    "QualityLimit",
    "QualityResult",
    "QualityStatus",
    "SectorContract",
    "UnitEligibility",
    "UnitLot",
    "UnitLotCheck",
    "check_quality",
    "convert_quantity",
    "unit_factor",
]


def text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FuturesValidationError(f"{name} is required")
    return value.strip()


def names(values, name: str) -> frozenset[str]:
    if isinstance(values, str):
        raise FuturesValidationError(f"{name} is a collection of names, not one string")
    return frozenset(text(v, name) for v in values)


def table(values: Mapping, name: str) -> Mapping[str, Decimal]:
    """A read-only mapping of names to exact decimals."""
    return {text(k, f"{name} key"): exact_decimal(v, name) for k, v in dict(values).items()}


@dataclass(frozen=True, slots=True, kw_only=True)
class SectorContract:
    """Base of the sector wrappers: one generic contract plus sector terms.

    Subclasses add fields and override :meth:`_check`; the wrapped contract
    is never copied or altered, so everything generic (listing, positions,
    settlement, delivery) keeps working on ``contract``.
    """

    sector: ClassVar[str] = "generic"

    contract: FuturesInstrument

    def __post_init__(self):
        if not isinstance(self.contract, FuturesInstrument):
            raise FuturesValidationError(f"A {self.sector} contract wraps a FuturesInstrument")
        self._check()

    def _check(self) -> None:  # overridden by sectors
        return None

    # -- the wrapped contract -------------------------------------------------
    @property
    def instrument(self) -> FuturesInstrument:
        return self.contract

    @property
    def instrument_id(self) -> str:
        return str(self.contract.instrument_id)

    @property
    def deliverable(self) -> bool:
        return self.contract.settlement_terms.deliverable

    @property
    def final_price_source(self) -> FinalPriceSource:
        return self.contract.settlement_terms.final_price.source

    @property
    def grade_ids(self) -> frozenset[str]:
        terms = self.contract.delivery_terms
        return frozenset(str(g.grade_id) for g in terms.grades) if terms else frozenset()

    @property
    def location_ids(self) -> frozenset[str]:
        terms = self.contract.delivery_terms
        return frozenset(str(loc.location_id) for loc in terms.locations) if terms else frozenset()

    # -- checks used by subclasses --------------------------------------------
    def _fail(self, message: str) -> None:
        raise InvalidFuturesContractError(f"{self.instrument_id} ({self.sector}): {message}")

    def _require_deliverable(self, why: str) -> None:
        if not self.deliverable or self.contract.delivery_terms is None:
            self._fail(f"{why} needs a physically deliverable contract with delivery terms")

    def _require_cash(self, why: str) -> None:
        if self.deliverable:
            self._fail(f"{why} needs a cash-settled contract")

    def _require_final_price(self, why: str, *sources: FinalPriceSource) -> None:
        if self.final_price_source not in sources:
            allowed = ", ".join(s.value for s in sources)
            self._fail(f"{why} settles against {allowed}, not {self.final_price_source.value}")

    def _require_known_grades(self, keys: Iterable[str], what: str) -> None:
        unknown = set(keys) - self.grade_ids
        if self.grade_ids and unknown:
            self._fail(f"{what} names grades the contract does not list: {', '.join(sorted(unknown))}")

    def _require_known_locations(self, keys: Iterable[str], what: str) -> None:
        unknown = set(keys) - self.location_ids
        if self.location_ids and unknown:
            self._fail(f"{what} names locations the contract does not list: {', '.join(sorted(unknown))}")


def unit_factor(source: str, target: str) -> tuple[Decimal, bool]:
    """Targets per source for a pure unit change; :class:`InvalidFuturesQuantityError` across dimensions."""
    return _physical.unit_factor(source, target, error=InvalidFuturesQuantityError)


def convert_quantity(quantity, from_unit: str, to_unit: str,
                     factors: Iterable[PhysicalFactor] = ()) -> ConvertedQuantity:
    """Shared :func:`~commodex.instruments.base.support.physical.convert_quantity`, raising futures errors."""
    return _physical.convert_quantity(quantity, from_unit, to_unit, factors, error=InvalidFuturesQuantityError)

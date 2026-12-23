"""Gemstone forwards: carat weight, certification and individually identified lots.

Gemstones are not fungible. A forward names the lots and the individual
stones in each, with their carat weight and grading certificate. Delivery
must be exactly those stones unless substitution is agreed; the price is
per carat, so a lot's consideration is its certified carat weight times the
price.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import positive
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import MetalForward

__all__ = ["GemstoneForward", "GemstoneLot", "Stone"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Stone:
    stone_id: str
    carats: Decimal
    certificate: str | None = None
    grading_lab: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "stone_id", _text(self.stone_id, "stone"))
        object.__setattr__(self, "carats", positive(self.carats, "carat weight"))
        for name in ("certificate", "grading_lab"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)


@dataclass(frozen=True, slots=True, kw_only=True)
class GemstoneLot:
    lot_id: str
    stones: tuple[Stone, ...]

    def __post_init__(self):
        object.__setattr__(self, "lot_id", _text(self.lot_id, "lot"))
        stones = tuple(self.stones)
        if not stones or any(not isinstance(s, Stone) for s in stones):
            raise ForwardValidationError("A lot lists its stones")
        if len({s.stone_id for s in stones}) != len(stones):
            raise ForwardValidationError("Duplicate stone in a lot")
        object.__setattr__(self, "stones", stones)

    @property
    def carats(self) -> QuantityAmount:
        return QuantityAmount(sum((s.carats for s in self.stones), Decimal(0)), "carat")


@dataclass(frozen=True, slots=True, kw_only=True)
class GemstoneForward(MetalForward):
    lots: tuple[GemstoneLot, ...]
    certification_required: bool = True
    approved_labs: frozenset[str] | None = None
    substitution_permitted: bool = False

    def __post_init__(self):
        MetalForward.__post_init__(self)
        lots = tuple(self.lots)
        if not lots or any(not isinstance(lot, GemstoneLot) for lot in lots):
            raise ForwardValidationError("Name the identified lots")
        stone_ids = [s.stone_id for lot in lots for s in lot.stones]
        if len(set(stone_ids)) != len(stone_ids) or len({lot.lot_id for lot in lots}) != len(lots):
            raise ForwardValidationError("Lots and stones must be uniquely identified")
        object.__setattr__(self, "lots", lots)
        if self.approved_labs is not None:
            object.__setattr__(self, "approved_labs", frozenset(self.approved_labs))
        for stone in (s for lot in lots for s in lot.stones):
            if self.certification_required and not stone.certificate:
                raise ForwardValidationError(f"Stone {stone.stone_id} needs a grading certificate")
            if self.approved_labs is not None and stone.certificate and stone.grading_lab not in self.approved_labs:
                raise ForwardValidationError(f"Stone {stone.stone_id} is not graded by an approved lab")

    def lot(self, lot_id: str) -> GemstoneLot:
        for lot in self.lots:
            if lot.lot_id == lot_id:
                return lot
        raise ForwardValidationError(f"No lot {lot_id}")

    def delivery_problems(self, lot_id: str, delivered_stone_ids: Iterable[str]) -> tuple[str, ...]:
        """Stones missing from, or added to, an identified lot's delivery."""
        expected = {s.stone_id for s in self.lot(lot_id).stones}
        delivered = set(delivered_stone_ids)
        problems = [f"stone {s} not delivered" for s in sorted(expected - delivered)]
        if not self.substitution_permitted:
            problems.extend(f"stone {s} is not part of lot {lot_id}" for s in sorted(delivered - expected))
        return tuple(problems)

    def consideration(self, lot_id: str, price_per_carat) -> Money:
        terms = self.instrument.pricing_terms
        billed = self.lot(lot_id).carats.to(terms.quotation_unit.split("/", 1)[1])
        return Money(amount=billed.magnitude * _exact_decimal(price_per_carat, "price per carat"),
                     currency=terms.currency)

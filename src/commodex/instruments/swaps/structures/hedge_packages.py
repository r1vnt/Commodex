"""Hedge packages: a swap combined with basis, FX or option references.

A hedge package groups the swaps agreed together with references to the
other instruments that complete the hedge. Options and FX contracts are
referred to by :class:`~commodex.instruments.base.types.InstrumentReference`,
never imported: Swaps does not depend on those families. A basis swap in
the package is a swap trade like any other. Every component keeps its own
identity and settlement.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...base.types import InstrumentReference
from ..base import SwapPackage, SwapTrade
from ..exceptions import InvalidSwapPackageError

__all__ = [
    "HedgeComponentKind",
    "HedgePackage",
    "HedgeReference",
    "hedge_package",
]


class HedgeComponentKind(StrEnum):
    BASIS = "basis"  # a basis swap or other location/quality hedge outside this package's swaps
    FX = "fx"  # a currency forward or swap
    OPTION = "option"  # a cap, floor, collar or swaption
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class HedgeReference:
    kind: HedgeComponentKind
    reference: InstrumentReference
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", HedgeComponentKind(self.kind))
        if not isinstance(self.reference, InstrumentReference):
            raise InvalidSwapPackageError("A hedge component is named by an InstrumentReference")


@dataclass(frozen=True, slots=True, kw_only=True)
class HedgePackage:
    package: SwapPackage | None  # the swaps, when there are two or more
    swaps: tuple[SwapTrade, ...]
    references: tuple[HedgeReference, ...]
    hedged_item: str | None = None  # what is hedged, e.g. a production forecast or a supply contract

    def of_kind(self, kind: HedgeComponentKind | str) -> tuple[HedgeReference, ...]:
        kind = HedgeComponentKind(kind)
        return tuple(r for r in self.references if r.kind is kind)


def hedge_package(*, package_id: str, swaps: Sequence[SwapTrade], references: Sequence[HedgeReference] = (),
                  agreed_at: datetime, hedged_item: str | None = None,
                  description: str | None = None) -> HedgePackage:
    """At least one swap, plus references; a single swap needs at least one reference to be a package."""
    swaps, references = tuple(swaps), tuple(references)
    if not swaps:
        raise InvalidSwapPackageError("A hedge package holds at least one swap")
    if len(swaps) + len(references) < 2:
        raise InvalidSwapPackageError("A hedge package combines a swap with at least one other component")
    ids = [str(r.reference.instrument_id) for r in references]
    if len(set(ids)) != len(ids):
        raise InvalidSwapPackageError("An instrument is referenced twice")
    if set(ids) & {str(t.instrument.instrument_id) for t in swaps}:
        raise InvalidSwapPackageError("A swap in the package is not also a reference")
    package = SwapPackage(package_id=package_id, trades=swaps, agreed_at=agreed_at,
                          description=description) if len(swaps) > 1 else None
    if package is None and (agreed_at.tzinfo is None):
        raise InvalidSwapPackageError("agreed_at must be timezone-aware")
    return HedgePackage(package=package, swaps=swaps, references=references, hedged_item=hedged_item)

"""Individually identified stones and parcels with external grading evidence."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.units import Q_
from ...specifications.identifiers import _text
from ..contracts.commodity import references
from ..exceptions import SpotValidationError
from .common import MetalSpot, positive


@dataclass(frozen=True, slots=True, kw_only=True)
class GemstoneSpot(MetalSpot):
    lot_id: str
    carats: Decimal
    quality_reference: str
    certificate_references: tuple[str, ...] = ()
    stone_ids: tuple[str, ...] = ()

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "lot_id", _text(self.lot_id, "lot"))
        object.__setattr__(self, "carats", positive(self.carats, "carat weight"))
        _text(self.quality_reference, "quality reference")
        for name in ("certificate_references", "stone_ids"):
            ids = references(getattr(self, name), name)
            if len(set(ids)) != len(ids):
                raise SpotValidationError(f"Duplicate {name}")
            object.__setattr__(self, name, ids)

    @property
    def weight(self):
        return Q_(self.carats, "carat")
